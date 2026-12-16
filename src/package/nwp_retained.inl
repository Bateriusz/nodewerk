// Inner wire ownership parser for retained rendering. Included after the
// common raster instruction/root helpers in nwp_format.cpp.
constexpr std::uint32_t kRetainedMagic = 0x314c4452u;
constexpr std::uint32_t kRetainedMagicV2 = 0x324c4452u;
constexpr std::uint32_t kRetainedMagicV3 = 0x334c4452u;
constexpr std::uint32_t kRetainedMagicV4 = 0x344c4452u;
constexpr std::uint32_t kRetainedMagicV5 = 0x354c4452u;
constexpr std::uint32_t kRetainedMagicV6 = 0x364c4452u;
constexpr std::uint32_t kRetainedMagicV7 = 0x374c4452u;
constexpr std::uint32_t kNoRetainedValue = 0xffffffffu;

struct RetainedRow {
    std::uint32_t id, phase, role, order, image;
    std::uint32_t arguments, vertex, index, first_index, index_count, first_vertex, vertex_count;
    std::uint32_t pose, first_instance, instance_count, vs, ps, root;
    std::uint32_t color, depth, state, material, retained, light, face, clock, table, receiver, source_pass;
    std::uint32_t batch = 0u;
    std::uint32_t material_ordinal = 0u;
};

#include "nwp_retained_recipe.inl"
#include "nwp_retained_prototype.inl"

struct RetainedRecipeBank {
    std::array<RetainedRecipe, 2> producers;
    RetainedRecipe receiver;
};

struct RetainedImageShape {
    std::uint32_t width = 0u, height = 0u, branches = 0u, packed_texels = 0u;
    std::uint32_t material = 0u;
};

struct RetainedSampledShape {
    std::uint32_t producers = 0u, map_mask = 0u, caster_mask = 0u;
    std::array<RetainedImageShape, 2u> maps{};
};

struct RetainedSurfaceShape {
    std::uint32_t batches = 0u, lights = 0u, shadow_mask = 0u, caster_mask = 0u, instances = 0u, charged = 0u;
    std::array<std::uint32_t, 4u> triangles{};
    std::array<RetainedImageShape, 4u> images{};
};

#include "nwp_retained_v8_header.inl"
#include "nwp_retained_v12_header.inl"

bool ReadRetainedSurfaceHeader(const ParameterRecord& parameter, RetainedSurfaceShape& shape) {
    const auto& bytes = parameter.value;
    if (parameter.type != kRetainedDrawsTypeV7 || bytes.size() < 128u) return false;
    auto word = [&](std::size_t n) { return ReadU32(bytes.data() + 4u*n); };
    if (word(0) != kRetainedMagicV7 || word(1) != 7u || !word(3) || word(3) != parameter.parameter_id || word(4) != 2u) return false;
    shape.batches = word(5); shape.lights = word(6); shape.shadow_mask = word(7);
    shape.caster_mask = word(24); shape.instances = word(25); shape.charged = word(27);
    if (!shape.batches || shape.batches > 12u || !shape.lights || shape.lights > 8u ||
        shape.shadow_mask >= (1u << shape.lights) || std::popcount(shape.shadow_mask) > 4 || shape.caster_mask > 3u ||
        shape.instances < shape.batches || shape.instances > 2048u || shape.charged > 262144u ||
        word(2) != 6u * std::popcount(shape.shadow_mask) * std::popcount(shape.caster_mask) + 2u * shape.lights + 4u + shape.batches ||
        word(2) > kMaxRetainedDraws || bytes.size() != 128u + 128u * word(2)) return false;
    std::uint64_t total = 0u, image_bytes = 0u;
    for (auto i = 0u; i < 4u; ++i) {
        shape.triangles[i] = word(20u + i);
        if (!shape.triangles[i]) return false;
        total += shape.triangles[i];
        auto& image = shape.images[i];
        image.width = word(8u + 3u*i); image.height = word(9u + 3u*i); image.branches = word(10u + 3u*i);
        if (image.width < 2u || image.width > 1024u || image.width != image.height ||
            (image.width & (image.width - 1u)) || image.branches != 1u) return false;
        for (auto extent = image.width; extent; extent /= 2u) image.packed_texels += extent * extent;
        image_bytes += 16ull * image.width * image.height + 4ull * image.packed_texels;
    }
    if (total != word(26) || total > 16384u || image_bytes > 64ull * 1024u * 1024u) return false;
    for (auto i = 28u; i < 32u; ++i) if (word(i)) return false;
    return true;
}

bool ReadRetainedRows(const ParameterRecord& parameter, std::uint32_t& table,
                      std::vector<RetainedRow>& rows, RetainedImageShape* image = nullptr,
                      RetainedSampledShape* sampled = nullptr) {
    if (parameter.type == kRetainedDrawsTypeV12) {
        RetainedV12Shape shape;
        if (!ReadRetainedV12Header(parameter, shape)) return false;
        table = shape.window.table;
        return ReadRetainedV12Rows(parameter, shape, rows);
    }
    if (parameter.type == kRetainedDrawsTypeV8 || parameter.type == kRetainedDrawsTypeV9 || parameter.type == kRetainedDrawsTypeV10 || parameter.type == kRetainedDrawsTypeV11)
        return ReadRetainedCompositionRows(parameter, table, rows);
    const auto& value = parameter.value;
    const auto version = parameter.type == kRetainedDrawsTypeV7 ? 7u : parameter.type == kRetainedDrawsTypeV6 ? 6u : parameter.type == kRetainedDrawsTypeV5 ? 5u : parameter.type == kRetainedDrawsTypeV4 ? 4u : parameter.type == kRetainedDrawsTypeV3 ? 3u : parameter.type == kRetainedDrawsTypeV2 ? 2u : 1u;
    const auto magic = version == 7u ? kRetainedMagicV7 : version == 6u ? kRetainedMagicV6 : version == 5u ? kRetainedMagicV5 : version == 4u ? kRetainedMagicV4 : version == 3u ? kRetainedMagicV3 : version == 2u ? kRetainedMagicV2 : kRetainedMagic;
    if (!IsRetainedDrawsType(parameter.type) || value.size() < 16u ||
        ReadU32(value.data()) != magic || ReadU32(value.data() + 4u) != version) return false;
    const auto count = ReadU32(value.data() + 8u);
    table = ReadU32(value.data() + 12u);
    const bool static_bank = version == 3u || version == 5u;
    const auto header = version == 7u ? 128u : version == 4u || version == 6u ? 64u : static_bank ? 32u : 16u;
    const bool bad_count = version == 7u ? (count < 1u || count > kMaxRetainedDraws) : version == 6u ? (count != 8u && count != 20u && count != 32u) :
        static_bank ? count != 16u : count < 17u || count > kMaxRetainedDraws;
    if (!table || bad_count || value.size() != header + 128u * count ||
        parameter.name != "nw.buffer.init." + std::to_string(table) || parameter.phase != "initialization" ||
        parameter.component_count != value.size() / 4u || parameter.timeline_start_frame || parameter.timeline_end_frame ||
        parameter.timeline_step || parameter.timeline_interpolation != "none") return false;
    if (version == 7u) {
        RetainedSurfaceShape shape;
        if (!ReadRetainedSurfaceHeader(parameter, shape)) return false;
    }
    if (static_bank) {
        RetainedImageShape shape;
        shape.width = ReadU32(value.data() + 16u);
        shape.height = ReadU32(value.data() + 20u);
        shape.branches = ReadU32(value.data() + 24u);
        auto extent = [](std::uint32_t n) { return n >= 2u && n <= 1024u && !(n & (n - 1u)); };
        if (!extent(shape.width) || !extent(shape.height) || shape.branches < 1u || shape.branches > 2u ||
            std::uint64_t(shape.width) * shape.height * shape.branches > 1048576u || ReadU32(value.data() + 28u)) return false;
        auto w = shape.width, h = shape.height;
        while (true) {
            shape.packed_texels += w * h;
            if (w == 1u || h == 1u) break;
            w /= 2u; h /= 2u;
        }
        if (image) *image = shape;
    }
    if (version == 6u) {
        RetainedSampledShape shape;
        if (table != parameter.parameter_id || ReadU32(value.data() + 16u) != 2u) return false;
        shape.caster_mask = ReadU32(value.data() + 44u);
        if (shape.caster_mask > 3u || count != 8u + 12u * ((shape.caster_mask & 1u) + (shape.caster_mask >> 1u))) return false;
        for (auto off = 48u; off < 64u; off += 4u) if (ReadU32(value.data() + off)) return false;
        for (auto bank = 0u; bank < 2u; ++bank) {
            auto& map = shape.maps[bank];
            const auto offset = 20u + bank * 12u;
            map.width = ReadU32(value.data() + offset);
            map.height = ReadU32(value.data() + offset + 4u);
            map.branches = ReadU32(value.data() + offset + 8u);
            auto extent = [](std::uint32_t n) { return n >= 2u && n <= 1024u && !(n & (n - 1u)); };
            if (!extent(map.width) || !extent(map.height) || map.branches < 1u || map.branches > 2u ||
                std::uint64_t(map.width) * map.height * map.branches > 1048576u) return false;
            for (auto w = map.width, h = map.height;; w /= 2u, h /= 2u) {
                map.packed_texels += w * h;
                if (w == 1u || h == 1u) break;
            }
        }
        if (sampled) *sampled = shape;
    }
    if (version == 4u) {
        RetainedSampledShape shape;
        shape.producers = ReadU32(value.data() + 16u);
        shape.map_mask = ReadU32(value.data() + 20u);
        if (shape.producers < 1u || shape.producers > 2u || !shape.map_mask ||
            (shape.map_mask >> shape.producers) || ReadU32(value.data() + 56u) || ReadU32(value.data() + 60u)) return false;
        for (std::uint32_t bank = 0u; bank < 2u; ++bank) {
            auto& map = shape.maps[bank];
            const auto offset = 24u + bank * 16u;
            map.width = ReadU32(value.data() + offset);
            map.height = ReadU32(value.data() + offset + 4u);
            map.branches = ReadU32(value.data() + offset + 8u);
            map.material = ReadU32(value.data() + offset + 12u);
            if (!(shape.map_mask & (1u << bank))) {
                if (map.width || map.height || map.branches || map.material) return false;
                continue;
            }
            auto extent = [](std::uint32_t n) { return n >= 2u && n <= 1024u && !(n & (n - 1u)); };
            if (!extent(map.width) || !extent(map.height) || map.branches < 1u || map.branches > 2u ||
                std::uint64_t(map.width) * map.height * map.branches > 1048576u || map.material > 65535u) return false;
            auto w = map.width, h = map.height;
            while (true) {
                map.packed_texels += w * h;
                if (w == 1u || h == 1u) break;
                w /= 2u; h /= 2u;
            }
        }
        if (sampled) *sampled = shape;
    }
    for (std::uint32_t i = 0u; i < count; ++i) {
        std::array<std::uint32_t, 29u> w;
        const auto row = value.data() + header + i * 128u;
        for (std::size_t j = 0u; j < w.size(); ++j) w[j] = ReadU32(row + j * 4u);
        if (version == 1u && w[27]) return false;
        if (!static_bank && version != 4u && version != 6u && version != 7u && w[28]) return false;
        if (version == 4u && (w[28] > 65535u || (w[1] && w[28]))) return false;
        for (auto j = version == 7u ? 30u : w.size(); j < 32u; ++j) if (ReadU32(row + j * 4u)) return false;
        rows.push_back({w[0], w[1], w[2], w[3], w[4], w[5], w[6], w[7], w[8], w[9], w[10], w[11],
                        w[12], w[13], w[14], w[15], w[16], w[17], w[18], w[19], w[20], w[21], w[22], w[23],
                        w[24], w[25], w[26], w[27], w[28], version == 7u ? ReadU32(row + 116u) : 0u});
    }
    return true;
}

using RetainedResources = std::map<std::uint32_t, const ResourceDescriptor*>;
using RetainedRoots = std::map<std::uint32_t, const RootSignatureRecord*>;
using RetainedShaders = std::map<std::uint32_t, const ShaderRecord*>;
using RetainedOperands = OperandType;

struct RetainedProducer {
    std::size_t start, end;
    std::uint32_t vertex, index, color, depth, root, vertices;
    std::uint32_t image = 0u, work = 0u;
    std::uint32_t sampled_image = 0u, sampled_root = 0u;
};

struct RetainedProgram {
    const RetainedResources& resources;
    const RetainedRoots& roots;
    const RetainedShaders& shaders;
    std::uint32_t version;
    RasterOwnership proof;
    std::uint32_t shell_geometry=0xffffffffu;

    std::string_view InitFamily() const { return version == 12u ? kRetainedInitV12 : version == 10u ? kRetainedInitV10 : version == 9u ? kRetainedInitV9 : version == 8u ? kRetainedInitV8 : version == 7u ? kRetainedInitV7 : version == 6u ? kRetainedInitV6 : version == 5u ? kRetainedInitV5 : version == 4u ? kRetainedInitV4 : version == 3u ? kRetainedInitV3 : version == 2u ? kRetainedInitV2 : kRetainedInit; }
    std::string_view SurfaceFamily() const { return version == 12u ? kRetainedSurfaceV12 : version == 10u ? kRetainedSurfaceV10 : version == 9u ? kRetainedSurfaceV9 : version == 8u ? kRetainedSurfaceV8 : version == 7u ? kRetainedSurfaceV7 : version == 6u ? kRetainedSurfaceV6 : version == 5u ? kRetainedSurfaceV5 : version == 4u ? kRetainedSurfaceV4 : version == 3u ? kRetainedSurfaceV3 : version == 2u ? kRetainedSurfaceV2 : kRetainedSurface; }
    std::string_view OutputFamily() const { return version == 12u ? kRetainedOutputV12 : version == 10u ? kRetainedOutputV10 : version == 9u ? kRetainedOutputV9 : version == 8u ? kRetainedOutputV8 : version == 7u ? kRetainedOutputV7 : version == 6u ? kRetainedOutputV6 : version == 5u ? kRetainedOutputV5 : version == 4u ? kRetainedOutputV4 : version == 3u ? kRetainedOutputV3 : version == 2u ? kRetainedOutputV2 : kRetainedOutput; }

    const ResourceDescriptor* Storage(std::uint32_t id, std::string_view family,
                                      std::uint32_t slot, std::uint64_t size = 0u) {
        const auto found = resources.find(id);
        if (found == resources.end()) return nullptr;
        const auto r = found->second;
        if (r->pass_family != family || !RetainedDescriptorShape(*r) || r->binding_slot != slot ||
            (size && r->size_bytes != size)) return nullptr;
        proof.resources.insert(id);
        return r;
    }
};

struct RetainedView {
    std::string_view name, usage;
    std::uint32_t slot;
    std::uint32_t& resource;
};

struct RetainedCursor {
    const std::vector<Instruction>& ops;
    std::size_t pos, end;
    RetainedProgram& program;

    bool Exact(std::string_view code, std::initializer_list<RasterArg> args) {
        return pos < end && RasterExact(ops[pos++], code, args);
    }

    const Instruction* Take(std::string_view code, std::initializer_list<RasterType> types) {
        if (pos >= end || !RasterSignature(ops[pos], code, types)) return nullptr;
        return &ops[pos++];
    }

    bool Root(std::string_view phase, std::string_view family, bool graphics, std::uint32_t& root,
              std::initializer_list<RetainedView> views) {
        return RootViews(phase, family, graphics, root, views);
    }

    bool RootViews(std::string_view phase, std::string_view family, bool graphics, std::uint32_t& root,
                   std::span<const RetainedView> views) {
        using T = RasterType;
        const auto suffix = graphics ? ".set_graphics_root_signature" : ".set_root_signature";
        const auto selected = Take(std::string(phase) + suffix, {T::RootSignatureRef});
        if (!selected) return false;
        const auto rid = selected->operands[0].u32;
        if (!program.roots.count(rid) || (root && root != rid)) return false;
        root = rid;
        std::vector<std::tuple<std::string_view, std::string_view, std::uint32_t>> expected;
        for (const auto& view : views) expected.emplace_back(view.name, view.usage, view.slot);
        if (!RasterRoot(*program.roots.at(root), family, expected)) return false;
        if (program.version == 8u || program.version == 9u || program.version == 10u || program.version == 12u) {
            std::vector<SerializedRootParameter> parameters;
            std::vector<SerializedDescriptorRange> ranges;
            std::vector<Diagnostic> diagnostics;
            std::uint32_t flags = 0u, version = 0u;
            if (!ParseRootSignatureBlob(program.roots.at(root)->blob, parameters, ranges, diagnostics, &flags, &version) ||
                !diagnostics.empty() || version != 1u || flags != (graphics ? 1u : 0u) || parameters.size() != expected.size()) return false;
            std::size_t range_index = 0u;
            for (std::size_t i = 0u; i < expected.size(); ++i) {
                const auto& [name, usage, slot] = expected[i];
                const auto& parameter = parameters[i];
                if (parameter.visibility) return false;
                if (usage == "cbv") {
                    if (parameter.type != 1u || parameter.value0 != slot || parameter.value1 || parameter.value2 != 1u) return false;
                } else {
                    if (parameter.type || parameter.value0 != range_index || parameter.value1 != 1u || range_index >= ranges.size()) return false;
                    const auto& range = ranges[range_index++];
                    if (range.type != (usage == "srv" ? 0u : 1u) || range.count != 1u ||
                        range.base_register != slot || range.space || range.offset) return false;
                }
            }
            if (range_index != ranges.size()) return false;
        }
        program.proof.roots.insert(root);
        std::uint32_t parameter = 0u;
        for (auto& view : views) {
            if (view.usage == "cbv") {
                const auto op = graphics ? ".set_graphics_root_constants" : ".set_root_constants";
                if (!Exact(std::string(phase) + op, {{T::U32, parameter}, {T::ResourceRef, view.resource}, {T::U32, 1u}})) return false;
            } else {
                const auto op = graphics ? ".set_graphics_descriptor_table" : ".set_descriptor_table";
                const auto table = Take(std::string(phase) + op, {T::U32, T::String, T::ResourceRef});
                if (!table || table->operands[0].u32 != parameter || table->operands[1].string_value != "cbv_srv_uav" ||
                    (view.resource && view.resource != table->operands[2].u32)) return false;
                view.resource = table->operands[2].u32;
                if (!view.resource) return false;
            }
            program.proof.bindings.insert({root, parameter++, view.resource});
        }
        return true;
    }

    bool Dispatch(std::string_view phase, std::string_view family, std::string_view entry, std::uint32_t root,
                  std::uint32_t x, std::uint32_t y, std::uint32_t tx, std::uint32_t ty, std::uint32_t* repeated = nullptr) {
        using T = RasterType;
        const auto op = Take(std::string(phase) + ".dispatch", {T::U32, T::U32, T::U32, T::ShaderRef});
        if (!op) return false;
        const auto& a = op->operands;
        const auto sid = a[3].u32;
        if (a[0].u32 != x || a[1].u32 != y || a[2].u32 != 1u || !program.shaders.count(sid) ||
            !RasterShader(*program.shaders.at(sid), family, root, entry, "cs_6_0", tx, ty, 1u)) return false;
        if (repeated && *repeated) return sid == *repeated;
        if (repeated) *repeated = sid;
        return program.proof.shaders.insert(sid).second;
    }

    bool InitCompute(std::string_view entry, std::uint32_t& root, std::initializer_list<RetainedView> views,
                     std::uint32_t count, std::uint32_t threads = 64u) {
        return Root("init", program.InitFamily(), false, root, views) &&
            Dispatch("init", program.InitFamily(), entry, root, (count + threads - 1u) / threads, 1u, threads, 1u);
    }

    bool Targets(std::string_view phase, const RetainedRow& r, bool camera = false,
                 const RetainedCompositionShape* aperture = nullptr) {
        using T = RasterType;
        if (!Exact(std::string(phase) + ".set_render_targets", {{T::ResourceRef, r.color}, {T::ResourceRef, r.depth}})) return false;
        const auto viewport = Take(std::string(phase) + ".set_viewport_scissor", {T::U32, T::U32, T::U32, T::U32});
        if (!viewport) return false;
        const auto& v = viewport->operands;
        if (!camera) {
            if (v[0].u32 || v[1].u32 || v[2].u32 != 512u || v[3].u32 != 512u) return false;
        } else if (aperture) {
            if (v[0].u32 || v[1].u32 || v[2].u32 != aperture->active_width || v[3].u32 != aperture->active_height) return false;
        } else {
            const auto c = program.resources.at(r.color);
            if (!v[2].u32 || !v[3].u32 || v[2].u32 > c->width || v[3].u32 > c->height ||
                (v[2].u32 != c->width && v[3].u32 != c->height) || v[0].u32 != (c->width - v[2].u32) / 2u ||
                v[1].u32 != (c->height - v[3].u32) / 2u) return false;
        }
        return Exact(std::string(phase) + ".set_indexed_mesh", {{T::ResourceRef, r.vertex}, {T::ResourceRef, r.index}});
    }

    bool Draw(std::string_view phase, const RetainedRow& row) {
        using T = RasterType;
        if (program.version == 12u) {
            constexpr std::string_view pixels[]{"", "RetainedShadowPS", "RetainedV12BasePS", "RetainedV12LightPS",
                "RetainedV12PostPS", "", "RetainedV12AdditivePS"};
            const auto vertex = row.role == 1u ? "RetainedV12ShadowVS" : "RetainedV12CameraVS";
            return row.role < std::size(pixels) && !pixels[row.role].empty() &&
                program.shaders.count(row.vs) && program.shaders.count(row.ps) &&
                RasterShader(*program.shaders.at(row.vs), program.SurfaceFamily(), row.root, vertex, "vs_6_0", 1u, 1u, 1u) &&
                RasterShader(*program.shaders.at(row.ps), program.SurfaceFamily(), row.root, pixels[row.role], "ps_6_0", 1u, 1u, 1u) &&
                program.proof.shaders.insert(row.vs).second && program.proof.shaders.insert(row.ps).second &&
                Exact(std::string(phase) + ".set_graphics_pipeline", {{T::ShaderRef, row.vs}}) &&
                Exact(std::string(phase) + ".execute_indirect", {{T::ResourceRef, row.arguments}, {T::U32, 1u}});
        }
        if (program.version == 8u || program.version == 9u || program.version == 10u) {
            constexpr std::string_view pixels8[]{"", "RetainedShadowPS", "RetainedV8BasePS", "RetainedV8LightPS", "RetainedV8PostPS"};
            constexpr std::string_view pixels9[]{"", "RetainedShadowPS", "RetainedV9BasePS", "RetainedV9LightPS", "RetainedV9PostPS"};
            constexpr std::string_view pixels10[]{"", "RetainedShadowPS", "RetainedV10BasePS", "RetainedV10LightPS", "RetainedV10PostPS"};
            const auto pixel = program.version == 10u ? pixels10 : program.version == 9u ? pixels9 : pixels8;
            const bool shell=program.version==10u && row.receiver==program.shell_geometry;
            if(shell && row.role!=2u && row.role!=4u)return false;
            const auto vertex = program.version==10u ? (shell ? "RetainedV10ShellCameraVS" : row.role==1u ? "RetainedV10ShadowVS" : "RetainedV10CameraVS") :
                program.version == 9u ? (row.role == 1u ? "RetainedV9ShadowVS" : "RetainedV9CameraVS") :
                (row.role == 1u ? "RetainedV8ShadowVS" : "RetainedV8CameraVS");
            return row.role >= 1u && row.role < std::size(pixels8) && program.shaders.count(row.vs) && program.shaders.count(row.ps) &&
                RasterShader(*program.shaders.at(row.vs), program.SurfaceFamily(), row.root, vertex, "vs_6_0", 1u, 1u, 1u) &&
                RasterShader(*program.shaders.at(row.ps), program.SurfaceFamily(), row.root, pixel[row.role], "ps_6_0", 1u, 1u, 1u) &&
                program.proof.shaders.insert(row.vs).second && program.proof.shaders.insert(row.ps).second &&
                Exact(std::string(phase) + ".set_graphics_pipeline", {{T::ShaderRef, row.vs}}) &&
                Exact(std::string(phase) + ".execute_indirect", {{T::ResourceRef, row.arguments}, {T::U32, 1u}});
        }
        constexpr std::string_view pixel[]{"RetainedProducerPS", "RetainedShadowPS", "RetainedAmbientPS", "RetainedLightPS", "RetainedPostPS", "RetainedOpaquePS", "RetainedAdditivePS"};
        const auto vertex = row.role == 0u ? "RetainedProducerVS" : row.role == 1u ? "RetainedShadowVS" : "RetainedCameraVS";
        const auto sampled_pixel = program.version == 4u && row.phase == 0u && row.role == 0u && row.state == 0x107u;
        return row.role < std::size(pixel) && (row.role < 5u || program.version == 7u) && program.shaders.count(row.vs) && program.shaders.count(row.ps) &&
            RasterShader(*program.shaders.at(row.vs), program.SurfaceFamily(), row.root, vertex, "vs_6_0", 1u, 1u, 1u) &&
            RasterShader(*program.shaders.at(row.ps), program.SurfaceFamily(), row.root, sampled_pixel ? "RetainedSampledProducerPS" : pixel[row.role], "ps_6_0", 1u, 1u, 1u) &&
            program.proof.shaders.insert(row.vs).second && program.proof.shaders.insert(row.ps).second &&
            Exact(std::string(phase) + ".set_graphics_pipeline", {{T::ShaderRef, row.vs}}) &&
            Exact(std::string(phase) + ".execute_indirect", {{T::ResourceRef, row.arguments}, {T::U32, 1u}});
    }

    bool Barrier(std::uint32_t state, std::uint32_t resource) {
        return Exact("frame.barrier", {{RasterType::U32, state}, {RasterType::ResourceRef, resource}});
    }
};

bool RetainedMeshRowsV1(RetainedProgram& p, const std::vector<RetainedRow>& rows,
                        std::vector<RetainedProducer>& producers, std::uint32_t& fragments) {
    const auto producer_count = rows.size() - 16u;
    std::size_t i = 0u;
    while (i < producer_count) {
        const auto first = i;
        const auto image = producers.size();
        if (image >= 2u || rows[i].image != image) return false;
        const auto& seed = rows[i];
        std::uint64_t vertices = 0u;
        std::set<std::uint32_t> materials;
        while (i < producer_count && rows[i].image == image) {
            const auto& r = rows[i];
            if (i - first >= 32u || r.phase || r.role || r.order != i - first || r.vertex != seed.vertex ||
                r.index != seed.index || r.color != seed.color || r.depth != seed.depth || r.root != seed.root ||
                r.clock || r.pose || r.light || r.retained || r.face != kNoRetainedValue || r.state < 0x100u || r.state > 0x102u ||
                r.material > 65535u || !materials.insert(r.material).second || r.first_index != vertices ||
                r.first_vertex != vertices || !r.index_count || r.index_count % 3u || r.vertex_count != r.index_count) return false;
            vertices += r.index_count;
            if (vertices > 4096u * 3u) return false;
            ++i;
        }
        if (!p.Storage(seed.vertex, kRetainedInit, 6u, 32u * vertices) ||
            !p.Storage(seed.index, kRetainedInit, 7u, 4u * vertices) ||
            !p.Storage(seed.color, kRetainedSurface, 0u) || !p.Storage(seed.depth, kRetainedSurface, 1u)) return false;
        producers.push_back({first, i, seed.vertex, seed.index, seed.color, seed.depth, seed.root, static_cast<std::uint32_t>(vertices)});
    }
    const auto& shadow = rows[i];
    const auto& ambient = rows[i + 12u];
    const auto& post = rows.back();
    if (!ambient.vertex_count || ambient.vertex_count % 24u || ambient.vertex_count > 24u * 1024u) return false;
    fragments = ambient.vertex_count / 24u;
    const auto surface = p.Storage(ambient.color, kRetainedSurface, 2u);
    const auto depth = p.Storage(ambient.depth, kRetainedSurface, 3u);
    if (!surface || !depth || surface->width != depth->width || surface->height != depth->height ||
        p.resources.at(2u)->size_bytes != 16ull * surface->width * surface->height ||
        !p.Storage(ambient.vertex, kRetainedInit, 2u, 24ull * fragments * 32u) ||
        !p.Storage(ambient.index, kRetainedInit, 3u, 36ull * fragments * 4u) ||
        !p.Storage(ambient.pose, kRetainedInit, 5u, 64ull * fragments) || !p.Storage(shadow.color, kRetainedSurface, 4u)) return false;
    for (std::uint32_t j = 0u; j < 16u; ++j) {
        const auto& r = rows[i + j];
        const auto role = j < 12u ? 1u : j == 12u ? 2u : j < 15u ? 3u : 4u;
        const auto light = j < 12u ? j / 6u + 1u : j == 13u || j == 14u ? j - 12u : 0u;
        const auto order = j < 12u ? j : role == 3u ? j - 13u : 0u;
        if (r.phase != 1u || r.role != role || r.order != order || r.state != 0x102u + role ||
            r.image != kNoRetainedValue || r.clock != 1u || r.light != light || r.face != (j < 12u ? j % 6u : kNoRetainedValue) ||
            r.material || r.retained != (j == 15u ? post.retained : 0u) || r.vertex != ambient.vertex || r.index != ambient.index ||
            r.pose != ambient.pose || r.first_index || r.first_vertex || r.index_count != 36u * fragments ||
            r.vertex_count != ambient.vertex_count) return false;
        if (j < 12u) {
            if (r.color != shadow.color || r.root != shadow.root || !p.Storage(r.depth, kRetainedSurface, 5u)) return false;
        } else if (r.color != ambient.color || r.depth != ambient.depth) return false;
    }
    return true;
}

bool RetainedMeshRowsV2(RetainedProgram& p, const std::vector<RetainedRow>& rows,
                        std::vector<RetainedProducer>& producers, std::uint32_t& fragments,
                        const RetainedSampledShape* maps = nullptr) {
    const bool v4 = p.version == 4u;
    if (v4 && maps == nullptr) return false;
    const auto first_frame = std::find_if(rows.begin(), rows.end(), [](const auto& r) { return r.phase != 0u; });
    const auto producer_count = static_cast<std::size_t>(first_frame - rows.begin());
    if (!producer_count) return false;
    std::size_t i = 0u;
    std::uint64_t total_vertices = 0u;
    while (i < producer_count) {
        const auto first = i;
        const auto image = producers.size();
        if (image >= 2u || rows[i].image != image) return false;
        const auto& seed = rows[i];
        std::uint64_t vertices = 0u;
        std::map<std::uint32_t, std::uint32_t> materials;
        std::set<std::pair<std::uint32_t, std::uint32_t>> ranges;
        const auto mapped = v4 && (maps->map_mask & (1u << image));
        std::uint32_t ordinary_root = 0u, sampled_root = 0u, sampled_image = 0u;
        bool darken = false, sampled_started = false;
        while (i < producer_count && rows[i].image == image) {
            const auto& r = rows[i];
            const auto material = materials.find(r.material);
            const bool sampled = v4 && r.state == 0x107u;
            if (r.phase || r.role || r.order != i - first || r.vertex != seed.vertex ||
                r.index != seed.index || r.color != seed.color || r.depth != seed.depth || (!v4 && r.root != seed.root) ||
                r.clock || r.pose || r.light || (!sampled && r.retained) || r.face != kNoRetainedValue ||
                r.receiver != kNoRetainedValue || (!sampled && (r.state < 0x100u || r.state > 0x102u)) ||
                r.material > 65535u || (material != materials.end() && material->second != r.state) ||
                (darken && r.state != 0x102u) || r.first_index != vertices || r.first_vertex != vertices ||
                !r.index_count || r.index_count % 3u || r.vertex_count != r.index_count) return false;
            if (v4) {
                if (!ranges.emplace(r.material, r.source_pass).second ||
                    (sampled_started && !sampled && r.state != 0x102u) ||
                    (mapped && (r.material == maps->maps[image].material) != sampled)) return false;
                if (sampled) {
                    if (!mapped || !r.retained || (sampled_image && sampled_image != r.retained) ||
                        (sampled_root && sampled_root != r.root)) return false;
                    sampled_image = r.retained; sampled_root = r.root; sampled_started = true;
                } else {
                    if (ordinary_root && ordinary_root != r.root) return false;
                    ordinary_root = r.root;
                }
            }
            materials.emplace(r.material, r.state);
            darken = darken || r.state == 0x102u;
            vertices += r.index_count;
            total_vertices += r.index_count;
            if (materials.size() > 32u || total_vertices > 3u * 16384u) return false;
            ++i;
        }
        if (!p.Storage(seed.vertex, p.InitFamily(), 6u, 32u * vertices) ||
            !p.Storage(seed.index, p.InitFamily(), 7u, 4u * vertices) ||
            !p.Storage(seed.color, p.SurfaceFamily(), 0u) || !p.Storage(seed.depth, p.SurfaceFamily(), 1u)) return false;
        if (v4 && bool(mapped) != bool(sampled_root)) return false;
        producers.push_back({first, i, seed.vertex, seed.index, seed.color, seed.depth,
            v4 ? ordinary_root : seed.root, static_cast<std::uint32_t>(vertices), 0u, 0u, sampled_image, sampled_root});
    }
    const auto receiver_count = static_cast<std::uint32_t>(producers.size());
    if (!receiver_count || (v4 && receiver_count != maps->producers) ||
        rows.size() != producer_count + 12u + 4u * receiver_count) return false;
    const auto first_camera = producer_count + 12u;
    const auto& shadow = rows[producer_count];
    const auto& ambient = rows[first_camera];
    std::set<std::uint32_t> receiver_materials;
    for (std::uint32_t receiver = 0u; receiver < receiver_count; ++receiver) {
        const auto& r = rows[first_camera + receiver];
        if (!r.vertex_count || r.vertex_count % 24u) return false;
        const auto count = r.vertex_count / 24u;
        if (count > 1536u - fragments || r.first_vertex != 24u * fragments || r.first_index != 36u * fragments ||
            r.index_count != 36u * count || r.material > 65535u || !receiver_materials.insert(r.material).second) return false;
        fragments += count;
    }
    const auto surface = p.Storage(ambient.color, p.SurfaceFamily(), 2u);
    const auto depth = p.Storage(ambient.depth, p.SurfaceFamily(), 3u);
    if (!surface || !depth || surface->width != depth->width || surface->height != depth->height ||
        p.resources.at(2u)->size_bytes != 16ull * surface->width * surface->height ||
        !p.Storage(ambient.vertex, p.InitFamily(), 2u, 24ull * fragments * 32u) ||
        !p.Storage(ambient.index, p.InitFamily(), 3u, 36ull * fragments * 4u) ||
        !p.Storage(ambient.pose, p.InitFamily(), 5u, 64ull * fragments) || !p.Storage(shadow.color, p.SurfaceFamily(), 4u)) return false;
    for (std::uint32_t j = 0u; j < 12u; ++j) {
        const auto& r = rows[producer_count + j];
        if (r.phase != 1u || r.role != 1u || r.order != j || r.state != 0x103u || r.image != kNoRetainedValue ||
            r.receiver != kNoRetainedValue || r.clock != 1u || r.light != j / 6u + 1u || r.face != j % 6u ||
            r.material || r.retained || r.vertex != ambient.vertex || r.index != ambient.index || r.pose != ambient.pose ||
            r.first_index || r.first_vertex || r.index_count != 36u * fragments || r.vertex_count != 24u * fragments ||
            r.color != shadow.color || r.root != shadow.root || !p.Storage(r.depth, p.SurfaceFamily(), 5u)) return false;
    }
    // Each camera phase visits the same disjoint receiver partitions. Ordinals
    // and materials are scalar ownership fields, never relocated resource IDs.
    for (std::uint32_t phase = 0u; phase < 4u; ++phase) {
        const auto role = phase == 0u ? 2u : phase == 3u ? 4u : 3u;
        const auto light = role == 3u ? phase : 0u;
        const auto phase_root = rows[first_camera + phase * receiver_count].root;
        for (std::uint32_t receiver = 0u; receiver < receiver_count; ++receiver) {
            const auto& owned = rows[first_camera + receiver];
            const auto& r = rows[first_camera + phase * receiver_count + receiver];
            const auto order = role == 3u ? (phase - 1u) * receiver_count + receiver : receiver;
            if (r.phase != 1u || r.role != role || r.order != order || r.state != 0x102u + role ||
                r.image != receiver || r.receiver != receiver || r.clock != 1u || r.light != light ||
                r.face != kNoRetainedValue || r.material != owned.material || (phase != 3u && r.root != phase_root) ||
                (role != 4u && r.retained) || r.vertex != ambient.vertex || r.index != ambient.index || r.pose != ambient.pose ||
                r.first_index != owned.first_index || r.index_count != owned.index_count ||
                r.first_vertex != owned.first_vertex || r.vertex_count != owned.vertex_count ||
                r.color != ambient.color || r.depth != ambient.depth) return false;
        }
    }
    return true;
}

bool RetainedMeshRows(RetainedProgram& p, std::uint32_t table, const std::vector<RetainedRow>& rows,
                      std::vector<RetainedProducer>& producers, std::uint32_t& fragments,
                      const RetainedSampledShape* maps = nullptr) {
    if (!p.Storage(table, p.InitFamily(), 0u, (p.version == 4u ? 64u : 16u) + 128u * rows.size())) return false;
    for (std::size_t i = 0u; i < rows.size(); ++i) {
        const auto& r = rows[i];
        if (r.id != i || r.table != table || r.first_instance || r.instance_count != 1u ||
            !p.roots.count(r.root) || !p.shaders.count(r.vs) || !p.shaders.count(r.ps) ||
            !p.Storage(r.arguments, p.InitFamily(), 10u, 20u)) return false;
    }
    return p.version == 2u || p.version == 4u ? RetainedMeshRowsV2(p, rows, producers, fragments, maps)
                           : RetainedMeshRowsV1(p, rows, producers, fragments);
}

bool RetainedSampledImageInit(RetainedCursor& cursor, RetainedProgram& p,
                             const RetainedImageShape& shape, RetainedProducer& producer) {
    using T = RasterType;
    if (p.version != 4u || !shape.width || !producer.sampled_image) return false;
    std::uint32_t root = 0u, work_a = 0u, work_b = 0u, stages = 0u;
    const auto count = shape.width * shape.height;
    auto next_entry = [&]() -> std::string_view {
        if (cursor.pos + 4u >= cursor.end) return {};
        const auto& op = cursor.ops[cursor.pos + 4u];
        if (!RasterSignature(op, "init.dispatch", {T::U32, T::U32, T::U32, T::ShaderRef}) ||
            !p.shaders.count(op.operands[3].u32)) return {};
        return p.shaders.at(op.operands[3].u32)->entry_point;
    };
    auto stage = [&](std::string_view entry, std::uint32_t work) {
        return ++stages <= 29u && cursor.InitCompute(entry, root,
            {{"sampled_work_a", "uav", 6u, work_a}, {"sampled_work_b", "uav", 7u, work_b},
             {"sampled_image", "uav", 8u, producer.sampled_image}}, work);
    };
    std::uint32_t parity = 0u;
    for (std::uint32_t branch = 0u; branch < shape.branches; ++branch) {
        if (!stage("RetainedImageWorkCS", count)) return false;
        std::uint32_t transforms = 0u;
        while (next_entry() == "RetainedImageBranchAffineCS") {
            if (++transforms > 4u || !stage("RetainedImageBranchAffineCS", count)) return false;
        }
        if (branch && transforms % 2u != parity) return false;
        parity = transforms % 2u;
    }
    if (shape.branches == 2u && !stage("RetainedImageMergeCS", count)) return false;
    for (const auto entry : {"RetainedImageBlurXCS", "RetainedImageBlurYCS"}) {
        if (next_entry() == entry && (!stage(entry, count) || !stage(entry, count))) return false;
    }
    std::uint32_t transforms = 0u;
    while (next_entry() == "RetainedImageTransformCS") {
        if (++transforms > 4u || !stage("RetainedImageTransformCS", count)) return false;
    }
    if (!stage("RetainedImageStore15CS", count)) return false;
    auto w = shape.width, h = shape.height;
    while (w > 1u && h > 1u) {
        w /= 2u; h /= 2u;
        if (!stage("RetainedImageMip15CS", w * h)) return false;
    }
    return p.Storage(producer.sampled_image, p.InitFamily(), 11u, 4ull * shape.packed_texels) &&
        p.Storage(work_a, p.InitFamily(), 12u, 8ull * count * shape.branches) &&
        p.Storage(work_b, p.InitFamily(), 13u, 8ull * count * shape.branches);
}

bool RetainedInitProgram(const Package& package, RetainedProgram& p, std::uint32_t table,
                         const std::vector<RetainedRow>& rows, std::vector<RetainedProducer>& producers,
                         std::uint32_t fragments, std::size_t upload, std::size_t& first, std::uint32_t& attenuation,
                         std::uint32_t& attributes, const RetainedSampledShape* maps, const RetainedRecipeBank* recipes) {
    using T = RasterType;
    const auto& init = package.initialization;
    for (std::size_t i = upload + 1u; i + 1u < init.size(); ++i) {
        if (RasterExact(init[i + 1u], "init.set_descriptor_table", {{T::U32, 0u}, {T::String, 0u, "cbv_srv_uav"}, {T::ResourceRef, table}})) {
            first = i;
            break;
        }
    }
    if (!first) return false;
    RetainedCursor cursor{init, first, init.size(), p};
    std::uint32_t args_root = 0u, attenuation_root = 0u, receiver_root = 0u;
    for (const auto& r : rows) {
        auto args = r.arguments;
        if (!cursor.InitCompute("RetainedArgsCS", args_root, {{"draw_table", "srv", 0u, table}, {"arguments", "uav", 0u, args}}, 1u, 1u)) return false;
    }
    if (!cursor.InitCompute("RetainedAttenuationCS", attenuation_root, {{"attenuation", "uav", 0u, attenuation}}, 32u * 32u * 32u) ||
        !p.Storage(attenuation, p.InitFamily(), 1u, 32u * 32u * 32u * 4u)) return false;
    for (std::size_t bank = 0u; bank < producers.size(); ++bank) {
        auto& producer = producers[bank];
        std::uint32_t geometry_root = 0u, pack_root = 0u, mip_root = 0u;
        if (p.version == 4u && producer.sampled_image &&
            (maps == nullptr || !RetainedSampledImageInit(cursor, p, maps->maps[bank], producer))) return false;
        auto recipe = recipes ? recipes->producers[bank].resource : 0u;
        const auto geometry_ok = recipe ? cursor.InitCompute("RetainedProducerCS", geometry_root,
            {{"vertices", "uav", 0u, producer.vertex}, {"indices", "uav", 1u, producer.index},
             {"geometry_recipe", "srv", 0u, recipe}}, producer.vertices) :
            cursor.InitCompute("RetainedProducerCS", geometry_root,
                {{"vertices", "uav", 0u, producer.vertex}, {"indices", "uav", 1u, producer.index}}, producer.vertices);
        if (!geometry_ok || !cursor.Targets("init", rows[producer.start])) return false;
        if (p.version == 4u) {
            for (auto i = producer.start; i < producer.end; ++i) {
                const auto& row = rows[i];
                if (row.state == 0x107u) {
                    if (!cursor.Root("init", p.SurfaceFamily(), true, producer.sampled_root,
                            {{"sampled_image", "srv", 1u, producer.sampled_image}})) return false;
                } else if (!cursor.Root("init", p.SurfaceFamily(), true, producer.root,
                                        {{"attenuation", "srv", 0u, attenuation}})) return false;
                if (!cursor.Draw("init", row)) return false;
            }
        } else {
            if (!cursor.Root("init", p.SurfaceFamily(), true, producer.root, {{"attenuation", "srv", 0u, attenuation}})) return false;
            for (auto i = producer.start; i < producer.end; ++i) if (!cursor.Draw("init", rows[i])) return false;
        }
        if (!cursor.InitCompute("RetainedPackCS", pack_root, {{"color", "srv", 0u, producer.color},
                {"image_work", "uav", 0u, producer.work}, {"image", "uav", 1u, producer.image}}, 512u * 512u) ||
            !p.Storage(producer.image, p.InitFamily(), 8u, 4u * 349525u) || !p.Storage(producer.work, p.InitFamily(), 9u, 8u * 349525u)) return false;
        for (std::uint32_t side = 256u; side; side /= 2u)
            if (!cursor.InitCompute("RetainedMipCS", mip_root,
                {{"image_work", "uav", 0u, producer.work}, {"image", "uav", 1u, producer.image}}, side * side)) return false;
    }
    auto vertex = rows.back().vertex, index = rows.back().index;
    auto recipe = recipes ? recipes->receiver.resource : 0u;
    const auto receiver_ok = recipe ? cursor.InitCompute("RetainedReceiverCS", receiver_root,
        {{"vertices", "uav", 0u, vertex}, {"indices", "uav", 1u, index}, {"attributes", "uav", 2u, attributes},
         {"geometry_recipe", "srv", 0u, recipe}}, 36u * fragments) :
        cursor.InitCompute("RetainedReceiverCS", receiver_root,
            {{"vertices", "uav", 0u, vertex}, {"indices", "uav", 1u, index}, {"attributes", "uav", 2u, attributes}}, 36u * fragments);
    if (!receiver_ok || !p.Storage(attributes, p.InitFamily(), 4u, 32u * fragments)) return false;
    for (auto i = first; i < cursor.pos; ++i) p.proof.initialization.insert(i);
    p.proof.initialization.insert(upload);
    return true;
}

bool RetainedFrameProgram(const std::vector<Instruction>& frame, RetainedProgram& p,
                          const std::vector<RetainedRow>& rows, const std::vector<RetainedProducer>& producers,
                          std::uint32_t fragments, std::uint32_t attenuation, std::uint32_t attributes,
                          std::size_t begin, std::size_t end) {
    using T = RasterType;
    const auto start = producers.back().end;
    const auto receiver_count = p.version == 2u || p.version == 4u ? producers.size() : 1u;
    auto clock = 1u, output = 2u, poses = rows.back().pose;
    std::uint32_t pose_root = 0u, output_root = 0u, observed = 0u;
    RetainedCursor cursor{frame, begin, end, p};
    for (std::size_t receiver = 0u; receiver < receiver_count; ++receiver)
        if (rows[start + 12u + 3u * receiver_count + receiver].retained != producers[receiver].image) return false;
    if (!cursor.Exact("frame.set_timeline", {{T::U32, 1u}, {T::U64, 0u}}) ||
        !cursor.Root("frame", p.OutputFamily(), false, pose_root, {{"time", "cbv", 0u, clock},
            {"attributes", "srv", 0u, attributes}, {"poses", "uav", 0u, poses}}) ||
        !cursor.Dispatch("frame", p.OutputFamily(), "RetainedPoseCS", pose_root, (fragments + 63u) / 64u, 1u, 64u, 1u) ||
        !cursor.Barrier(4u, poses) || !cursor.Barrier(7u, poses)) return false;
    for (auto i = start; i < start + 12u; ++i) {
        const auto& row = rows[i];
        auto root = row.root;
        if (!cursor.Targets("frame", row) ||
            !cursor.Root("frame", p.SurfaceFamily(), true, root, {{"time", "cbv", 0u, clock}, {"poses", "srv", 0u, poses}}) ||
            !cursor.Draw("frame", row)) return false;
    }
    for (auto i = start; i < start + 12u; ++i) if (!cursor.Barrier(8u, rows[i].depth)) return false;
    const auto& ambient = rows[start + 12u];
    if (!cursor.Targets("frame", ambient, true)) return false;
    for (std::size_t receiver = 0u; receiver < receiver_count; ++receiver) {
        const auto& row = rows[start + 12u + receiver];
        auto root = row.root;
        if (!cursor.Root("frame", p.SurfaceFamily(), true, root,
                {{"time", "cbv", 0u, clock}, {"poses", "srv", 0u, poses}}) || !cursor.Draw("frame", row)) return false;
    }
    for (std::size_t i = 0u; i < 2u; ++i) {
        std::array<std::uint32_t, 6u> faces;
        for (std::size_t f = 0u; f < faces.size(); ++f) faces[f] = rows[start + i * 6u + f].depth;
        for (std::size_t receiver = 0u; receiver < receiver_count; ++receiver) {
            const auto& row = rows[start + 12u + (i + 1u) * receiver_count + receiver];
            auto root = row.root;
            if (!cursor.Root("frame", p.SurfaceFamily(), true, root, {{"time", "cbv", 0u, clock}, {"poses", "srv", 0u, poses},
                {"attenuation", "srv", 1u, attenuation}, {"shadow0", "srv", 2u, faces[0]}, {"shadow1", "srv", 3u, faces[1]},
                {"shadow2", "srv", 4u, faces[2]}, {"shadow3", "srv", 5u, faces[3]}, {"shadow4", "srv", 6u, faces[4]}, {"shadow5", "srv", 7u, faces[5]}}) ||
                !cursor.Draw("frame", row)) return false;
        }
    }
    for (std::size_t receiver = 0u; receiver < receiver_count; ++receiver) {
        const auto& post = rows[start + 12u + 3u * receiver_count + receiver];
        auto post_root = post.root, image = post.retained;
        if (!cursor.Barrier(8u, image) || !cursor.Root("frame", p.SurfaceFamily(), true, post_root,
            {{"time", "cbv", 0u, clock}, {"poses", "srv", 0u, poses}, {"image", "srv", 1u, image}}) ||
            !cursor.Draw("frame", post)) return false;
    }
    auto color = ambient.color;
    const auto c = p.resources.at(color);
    if (!cursor.Root("frame", p.OutputFamily(), false, output_root, {{"time", "cbv", 0u, clock},
            {"color", "srv", 0u, color}, {"image", "srv", 1u, observed}, {"output", "uav", 0u, output}}) ||
        !std::any_of(producers.begin(), producers.end(), [&](const auto& producer) { return producer.image == observed; }) ||
        !cursor.Barrier(4u, output) || !cursor.Dispatch("frame", p.OutputFamily(), "RetainedOutputCS", output_root,
            (c->width + 7u) / 8u, (c->height + 7u) / 8u, 8u, 8u) || cursor.pos != end) return false;
    p.proof.bodies.emplace(begin, end);
    return true;
}

// RDL3 has no graphics producer or animated receiver. Its static assembly
// and source15 image are distinct INIT products owned by one frame-only bank.
bool RetainedGroupRows(RetainedProgram& p, std::uint32_t table, const std::vector<RetainedRow>& rows,
                       std::uint32_t mask, const RetainedRecipeBank& recipes) {
    if (!p.Storage(table, p.InitFamily(), 0u, 64u + 128u * rows.size())) return false;
    const auto base = rows.size() - 8u;
    const auto& ambient = rows[base];
    const auto& aux = rows[base + 1u];
    const auto count = ambient.vertex_count;
    if (!count || count > 3u * 16384u || !ambient.index_count || !aux.index_count ||
        std::uint64_t(ambient.index_count) + aux.index_count != count || ambient.material == aux.material) return false;
    const auto color = p.Storage(ambient.color, p.SurfaceFamily(), 0u);
    const auto depth = p.Storage(ambient.depth, p.SurfaceFamily(), 1u);
    if (!color || !depth || color->width != depth->width || color->height != depth->height ||
        p.resources.at(2u)->size_bytes != 16ull * color->width * color->height ||
        !p.Storage(ambient.vertex, p.InitFamily(), 2u, 32ull * count) ||
        !p.Storage(ambient.index, p.InitFamily(), 3u, 4ull * count)) return false;
    std::uint32_t prototypes = 0u, placements = 0u;
    for (auto group = 0u; group < 2u; ++group) {
        const auto& data = recipes.producers[group];
        if (!data.resource || data.role != 3u || data.ordinal != group ||
            data.Count(RecipeWork) * 3ull != rows[base + group].index_count) return false;
        prototypes += data.Count(RecipePrimitive);
        placements += data.Count(RecipePlacement);
    }
    if (prototypes > 64u || placements > 2048u) return false;
    std::size_t next = 0u;
    auto row = [&](std::uint32_t group, std::uint32_t role, std::uint32_t light, std::uint32_t face,
                   std::uint32_t root) {
        const auto& r = rows[next];
        const auto& owner = rows[base + group];
        const bool post = role == 4u;
        if (r.id != next || r.order != next || r.phase != 1u || r.role != role || r.state != 0x102u + role ||
            r.table != table || r.clock != 1u || r.pose || r.first_instance || r.instance_count != 1u ||
            r.first_index != (group ? ambient.index_count : 0u) || r.first_vertex ||
            r.index_count != owner.index_count || r.vertex_count != count || r.vertex != ambient.vertex ||
            r.index != ambient.index || r.light != light || r.face != face || r.receiver != group ||
            r.material != owner.material || r.material > 65535u || r.source_pass != owner.source_pass ||
            r.source_pass > 65535u || r.image != (post ? group : kNoRetainedValue) ||
            (post ? !r.retained : r.retained != 0u) || !r.root || r.root != root || !p.roots.count(root) ||
            !p.shaders.count(r.vs) || !p.shaders.count(r.ps) || !p.Storage(r.arguments, p.InitFamily(), 7u, 20u)) return false;
        ++next;
        return role == 1u || (r.color == ambient.color && r.depth == ambient.depth);
    };
    for (auto light = 1u; light <= 2u; ++light) for (auto face = 0u; face < 6u; ++face)
        for (auto i = 0u; i < 2u; ++i)
            if ((mask & (1u << i)) && !row(i, 1u, light, face, rows.front().root)) return false;
    for (auto pass = 0u; pass < 4u; ++pass) for (auto i = 0u; i < 2u; ++i) {
        const auto light = pass == 1u || pass == 2u ? pass : 0u;
        const auto role = pass == 0u ? 2u : pass == 3u ? 4u : 3u;
        if (!row(i, role, light, 0u, rows[base + 2u*pass + (pass == 3u ? i : 0u)].root)) return false;
    }
    return next == rows.size();
}

bool RetainedStaticRows(RetainedProgram& p, std::uint32_t table, const std::vector<RetainedRow>& rows) {
    if (rows.size() != 16u || !p.Storage(table, p.InitFamily(), 0u, 2080u)) return false;
    const auto& ambient = rows[12u];
    const auto& shadow = rows.front();
    const auto& post = rows.back();
    const auto count = ambient.vertex_count;
    if (!count || count % 3u || count > 3u * 16384u || ambient.material > 65535u || ambient.source_pass > 65535u) return false;
    const auto color = p.Storage(ambient.color, p.SurfaceFamily(), 0u);
    const auto depth = p.Storage(ambient.depth, p.SurfaceFamily(), 1u);
    if (!color || !depth || color->width != depth->width || color->height != depth->height ||
        p.resources.at(2u)->size_bytes != 16ull * color->width * color->height ||
        !p.Storage(ambient.vertex, p.InitFamily(), 2u, 32ull * count) ||
        !p.Storage(ambient.index, p.InitFamily(), 3u, 4ull * count) ||
        !p.Storage(shadow.color, p.SurfaceFamily(), 2u)) return false;
    for (std::uint32_t i = 0u; i < 16u; ++i) {
        const auto& r = rows[i];
        const auto role = i < 12u ? 1u : i == 12u ? 2u : i < 15u ? 3u : 4u;
        const auto light = i < 12u ? i / 6u + 1u : role == 3u ? i - 12u : 0u;
        const auto order = i < 12u ? i : role == 3u ? i - 13u : 0u;
        if (r.id != i || r.phase != 1u || r.role != role || r.order != order || r.state != 0x102u + role ||
            r.table != table || r.clock != 1u || r.pose || r.first_instance || r.instance_count != 1u ||
            r.first_index || r.first_vertex || r.index_count != count || r.vertex_count != count ||
            r.vertex != ambient.vertex || r.index != ambient.index || r.light != light ||
            r.face != (i < 12u ? i % 6u : kNoRetainedValue) || r.image != (i == 15u ? 0u : kNoRetainedValue) ||
            r.receiver != (i < 12u ? kNoRetainedValue : 0u) ||
            r.material != (i < 12u ? 0u : ambient.material) || r.source_pass != (i < 12u ? 0u : ambient.source_pass) ||
            r.retained != (i == 15u ? post.retained : 0u) || !p.roots.count(r.root) ||
            !p.shaders.count(r.vs) || !p.shaders.count(r.ps) || !p.Storage(r.arguments, p.InitFamily(), 7u, 20u)) return false;
        if (i < 12u) {
            if (r.color != shadow.color || r.root != shadow.root || !p.Storage(r.depth, p.SurfaceFamily(), 3u)) return false;
        } else if (r.color != ambient.color || r.depth != ambient.depth) return false;
    }
    return true;
}

bool RetainedImageChain(RetainedCursor& cursor, const RetainedImageShape& shape, std::uint32_t image) {
    using T = RasterType;
    const auto& init = cursor.ops;
    auto& p = cursor.program;
    std::uint32_t work_a = 0u, work_b = 0u, image_root = 0u;
    const auto count = shape.width * shape.height;
    auto next_entry = [&]() -> std::string_view {
        // Every image stage has the same root and exactly three UAV bindings.
        if (cursor.pos + 4u >= cursor.end) return {};
        const auto& op = init[cursor.pos + 4u];
        if (!RasterSignature(op, "init.dispatch", {T::U32, T::U32, T::U32, T::ShaderRef}) ||
            !p.shaders.count(op.operands[3].u32)) return {};
        return p.shaders.at(op.operands[3].u32)->entry_point;
    };
    auto image_stage = [&](std::string_view entry, std::uint32_t work) {
        return cursor.InitCompute(entry, image_root, {{"image_work_a", "uav", 6u, work_a},
            {"image_work_b", "uav", 7u, work_b}, {"image", "uav", 8u, image}}, work);
    };
    std::uint32_t parity = 0u;
    for (std::uint32_t branch = 0u; branch < shape.branches; ++branch) {
        if (!image_stage("RetainedImageWorkCS", count)) return false;
        std::uint32_t transforms = 0u;
        while (next_entry() == "RetainedImageBranchAffineCS") {
            if (++transforms > 4u || !image_stage("RetainedImageBranchAffineCS", count)) return false;
        }
        if (branch && transforms % 2u != parity) return false;
        parity = transforms % 2u;
    }
    if (shape.branches == 2u && !image_stage("RetainedImageMergeCS", count)) return false;
    for (const auto entry : {"RetainedImageBlurXCS", "RetainedImageBlurYCS"}) {
        if (next_entry() == entry && (!image_stage(entry, count) || !image_stage(entry, count))) return false;
    }
    std::uint32_t transforms = 0u;
    while (next_entry() == "RetainedImageTransformCS") {
        if (++transforms > 4u || !image_stage("RetainedImageTransformCS", count)) return false;
    }
    if (!image_stage("RetainedImageStore15CS", count)) return false;
    auto w = shape.width, h = shape.height;
    while (w > 1u && h > 1u) {
        w /= 2u; h /= 2u;
        if (!image_stage("RetainedImageMip15CS", w * h)) return false;
    }
    if (!p.Storage(image, p.InitFamily(), 4u, 4ull * shape.packed_texels) ||
        !p.Storage(work_a, p.InitFamily(), 5u, 8ull * count * shape.branches) ||
        !p.Storage(work_b, p.InitFamily(), 6u, 8ull * count * shape.branches)) return false;
    return true;
}

bool RetainedStaticInit(const Package& package, RetainedProgram& p, std::uint32_t table,
                        const std::vector<RetainedRow>& rows, const RetainedImageShape& shape,
                        std::size_t upload, std::size_t& first, std::uint32_t& attenuation,
                        const RetainedSampledShape* maps = nullptr, const RetainedRecipeBank* recipes = nullptr) {
    using T = RasterType;
    const auto& init = package.initialization;
    for (std::size_t i = upload + 1u; i + 1u < init.size(); ++i) {
        if (RasterExact(init[i + 1u], "init.set_descriptor_table", {{T::U32, 0u}, {T::String, 0u, "cbv_srv_uav"}, {T::ResourceRef, table}})) {
            first = i;
            break;
        }
    }
    if (!first) return false;
    RetainedCursor cursor{init, first, init.size(), p};
    std::uint32_t args_root = 0u, attenuation_root = 0u, geometry_root = 0u;
    for (const auto& r : rows) {
        auto args = r.arguments;
        if (!cursor.InitCompute("RetainedArgsCS", args_root,
                {{"draw_table", "srv", 0u, table}, {"arguments", "uav", 0u, args}}, 1u, 1u)) return false;
    }
    auto vertex = rows.back().vertex, index = rows.back().index;
    if (!cursor.InitCompute("RetainedAttenuationCS", attenuation_root, {{"attenuation", "uav", 0u, attenuation}}, 32u * 32u * 32u) ||
        !p.Storage(attenuation, p.InitFamily(), 1u, 32u * 32u * 32u * 4u)) return false;
    if (recipes && maps) {
        if (recipes->producers[0].deformed != recipes->producers[1].deformed) return false;
        for (auto i = 0u; i < 2u; ++i) {
            auto recipe = recipes->producers[i].resource;
            const auto entry = recipes->producers[i].deformed ? kRetainedDeformedEntry : "RetainedStaticGroupCS";
            if (!cursor.InitCompute(entry, geometry_root, {{"vertices", "uav", 0u, vertex},
                {"indices", "uav", 1u, index}, {"draw_table", "srv", 1u, table}, {"geometry_recipe", "srv", 0u, recipe}},
                rows[rows.size() - 8u + i].index_count)) return false;
        }
        for (auto i = 0u; i < 2u; ++i)
            if (!RetainedImageChain(cursor, maps->maps[i], rows[rows.size() - 2u + i].retained)) return false;
    } else if (!cursor.InitCompute("RetainedStaticCS", geometry_root,
            {{"vertices", "uav", 0u, vertex}, {"indices", "uav", 1u, index}}, rows.back().vertex_count) ||
               !RetainedImageChain(cursor, shape, rows.back().retained)) return false;
    for (auto i = first; i < cursor.pos; ++i) p.proof.initialization.insert(i);
    p.proof.initialization.insert(upload);
    return true;
}

bool RetainedStaticFrame(const std::vector<Instruction>& frame, RetainedProgram& p,
                         const std::vector<RetainedRow>& rows, std::uint32_t attenuation,
                         std::size_t begin, std::size_t end) {
    using T = RasterType;
    auto clock = 1u, output = 2u;
    std::uint32_t output_root = 0u;
    RetainedCursor cursor{frame, begin, end, p};
    if (!cursor.Exact("frame.set_timeline", {{T::U32, 1u}, {T::U64, 0u}})) return false;
    const auto groups = p.version == 6u ? 2u : 1u;
    const auto base = rows.size() - 4u*groups;
    const auto casters = base / 12u;
    const auto& ambient = rows[base];
    std::array<std::uint32_t, 12u> shadows{};
    std::uint32_t shadow_color = 0u;
    for (std::size_t i = 0u; i < shadows.size(); ++i) {
        // With no casters, the clears are the sole authority for the private
        // shadow attachments. Bind these same resources to both light draws.
        if (cursor.pos >= end || !RasterSignature(frame[cursor.pos], "frame.set_render_targets",
                                                  {T::ResourceRef, T::ResourceRef})) return false;
        const auto& bindings = frame[cursor.pos].operands;
        if (!i) shadow_color = bindings[0].u32;
        shadows[i] = bindings[1].u32;
        auto target = ambient;
        target.color = shadow_color;
        target.depth = shadows[i];
        if (!p.Storage(shadow_color, p.SurfaceFamily(), 2u) ||
            !p.Storage(shadows[i], p.SurfaceFamily(), 3u) || !cursor.Targets("frame", target)) return false;
        for (auto j = 0u; j < casters; ++j) {
            const auto& row = rows[i*casters + j];
            auto root = row.root;
            if (row.color != shadow_color || row.depth != shadows[i] ||
                !cursor.Root("frame", p.SurfaceFamily(), true, root, {{"time", "cbv", 0u, clock}}) ||
                !cursor.Draw("frame", row)) return false;
        }
    }
    for (const auto depth : shadows) if (!cursor.Barrier(8u, depth)) return false;
    auto ambient_root = ambient.root;
    if (!cursor.Targets("frame", ambient, true)) return false;
    for (auto i = 0u; i < groups; ++i)
        if (!cursor.Root("frame", p.SurfaceFamily(), true, ambient_root, {{"time", "cbv", 0u, clock}}) ||
            !cursor.Draw("frame", rows[base + i])) return false;
    for (auto light = 0u; light < 2u; ++light) for (auto i = 0u; i < groups; ++i) {
        const auto& row = rows[base + (light+1u)*groups + i];
        auto root = row.root;
        auto* faces = shadows.data() + 6u*light;
        if (!cursor.Root("frame", p.SurfaceFamily(), true, root, {{"time", "cbv", 0u, clock},
            {"attenuation", "srv", 1u, attenuation}, {"shadow0", "srv", 2u, faces[0]}, {"shadow1", "srv", 3u, faces[1]},
            {"shadow2", "srv", 4u, faces[2]}, {"shadow3", "srv", 5u, faces[3]}, {"shadow4", "srv", 6u, faces[4]}, {"shadow5", "srv", 7u, faces[5]}}) ||
            !cursor.Draw("frame", row)) return false;
    }
    for (auto i = 0u; i < groups; ++i) {
        const auto& post = rows[base + 3u*groups + i];
        auto post_root = post.root, image = post.retained;
        if (!cursor.Barrier(8u, image) || !cursor.Root("frame", p.SurfaceFamily(), true, post_root,
            {{"time", "cbv", 0u, clock}, {"image", "srv", 1u, image}}) || !cursor.Draw("frame", post)) return false;
    }
    auto color = ambient.color;
    const auto c = p.resources.at(color);
    if (!cursor.Root("frame", p.OutputFamily(), false, output_root, {{"time", "cbv", 0u, clock},
            {"color", "srv", 0u, color}, {"output", "uav", 0u, output}}) ||
        !cursor.Barrier(4u, output) || !cursor.Dispatch("frame", p.OutputFamily(), "RetainedOutputCS", output_root,
            (c->width + 7u) / 8u, (c->height + 7u) / 8u, 8u, 8u) || cursor.pos != end) return false;
    p.proof.bodies.emplace(begin, end);
    return true;
}

struct RetainedCreation {
    std::map<std::uint32_t, std::size_t> resources, roots, shaders;
};

bool RetainedCreations(const std::vector<Instruction>& init, RetainedCreation& records) {
    using T = RasterType;
    for (std::size_t i = 0u; i < init.size(); ++i) {
        const auto& op = init[i];
        const auto& a = op.operands;
        if (op.opcode == "init.create_resource") {
            if (!RasterSignature(op, op.opcode, {T::ResourceRef}) || !records.resources.emplace(a[0].u32, i).second) return false;
        } else if (op.opcode == "init.create_root_signature") {
            if (!RasterSignature(op, op.opcode, {T::RootSignatureRef}) || !records.roots.emplace(a[0].u32, i).second) return false;
        } else if (op.opcode == "init.create_pipeline") {
            if (!RasterSignature(op, op.opcode, {T::ShaderRef, T::RootSignatureRef}) || !records.shaders.emplace(a[0].u32, i).second) return false;
        } else if (op.opcode == kRasterPipeline || op.opcode == "init.create_graphics_pipeline") {
            if (a.size() < 2u || a[0].type != T::ShaderRef || a[1].type != T::ShaderRef ||
                !records.shaders.emplace(a[0].u32, i).second || !records.shaders.emplace(a[1].u32, i).second) return false;
        }
    }
    return true;
}

bool RetainedCheckCreations(const std::vector<Instruction>& init, RetainedProgram& p,
                            const RetainedCreation& cr, const std::vector<RetainedRow>& rows, std::size_t first) {
    using T = RasterType;
    auto claim = [&](const auto& ids, const auto& record) {
        for (const auto id : ids) {
            const auto found = record.find(id);
            if (found == record.end() || found->second >= first) return false;
            p.proof.initialization.insert(found->second);
        }
        return true;
    };
    if (!cr.resources.count(1u) || !cr.resources.count(2u) || cr.resources.at(1u) >= first || cr.resources.at(2u) >= first ||
        !claim(p.proof.resources, cr.resources) || !claim(p.proof.roots, cr.roots) || !claim(p.proof.shaders, cr.shaders)) return false;
    for (const auto& r : rows) {
        const auto index = cr.shaders.at(r.vs);
        if (index != cr.shaders.at(r.ps) || index <= cr.roots.at(r.root) || index <= cr.resources.at(r.color) || index <= cr.resources.at(r.depth) ||
            !RasterExact(init[index], kRasterPipeline, {{T::ShaderRef, r.vs}, {T::ShaderRef, r.ps}, {T::RootSignatureRef, r.root},
                {T::ResourceRef, r.color}, {T::ResourceRef, r.depth}, {T::U32, r.state}})) return false;
    }
    for (auto sid : p.proof.shaders) {
        const auto s = p.shaders.at(sid);
        const auto index = cr.shaders.at(sid);
        if (s->target == "cs_6_0" && (index <= cr.roots.at(s->root_signature_id) ||
            !RasterExact(init[index], "init.create_pipeline", {{T::ShaderRef, sid}, {T::RootSignatureRef, s->root_signature_id}}))) return false;
    }
    return true;
}

#include "nwp_retained_v7.inl"
#include "nwp_retained_v8.inl"
#include "nwp_retained_v12_recipes.inl"
#include "nwp_retained_v12.inl"

bool ClaimRetainedRecipes(RetainedProgram& p, const RetainedRecipeBank& recipes,
                          const std::vector<RetainedProducer>& producers, std::uint32_t fragments,
                          const std::vector<RetainedRow>& rows, const RetainedCreation& creations,
                          const std::map<std::uint32_t, std::size_t>& uploads, std::size_t first) {
    auto claim = [&](std::uint32_t id) {
        const auto upload = uploads.find(id), creation = creations.resources.find(id);
        if (upload == uploads.end() || creation == creations.resources.end() ||
            creation->second >= upload->second || upload->second >= first ||
            !p.Storage(id, p.InitFamily(), kRetainedGeometryRecipeSlot)) return false;
        return p.proof.initialization.insert(upload->second).second;
    };
    if (p.version == 6u)
        return !recipes.receiver.resource && claim(recipes.producers[0].resource) && claim(recipes.producers[1].resource);
    std::uint32_t placements = 0u;
    for (std::size_t i = 0; i < recipes.producers.size(); ++i) {
        const auto& recipe = recipes.producers[i];
        if (i >= producers.size()) {
            if (recipe.resource) return false;
            continue;
        }
        if (!claim(recipe.resource) || !ValidateRetainedProducerRecipe(recipe, producers[i].vertices / 3u)) return false;
        placements += recipe.Count(RecipePlacement);
    }
    return placements <= 2048u && claim(recipes.receiver.resource) &&
        ValidateRetainedReceiverRecipe(recipes.receiver, fragments, rows, producers.back().end + 12u,
                                       static_cast<std::uint32_t>(producers.size()));
}

bool ParseRetainedOwnership(const Package& package, RasterOwnership& proof, bool frozen_wire=false) {
    using T = RasterType;
    if (!HasRetainedRecords(package) || (!frozen_wire && !AdvertisesRaster(package.capability))) return false;
    if(frozen_wire) {
        std::set<std::uint32_t> parameter_ids;
        std::set<std::string_view> parameter_names;
        for(const auto& record:package.parameters)
            if(!record.parameter_id||!parameter_ids.insert(record.parameter_id).second||
               !parameter_names.insert(record.name).second)return false;
    }
    const bool graphics_producer = std::any_of(package.parameters.begin(), package.parameters.end(),
        [](const auto& parameter) { return parameter.type == kRetainedDrawsType || parameter.type == kRetainedDrawsTypeV2 ||
            parameter.type == kRetainedDrawsTypeV4; });
    for (auto op : kRetainedInitGraphics) {
        const auto& cap = package.capability.required_init_instructions;
        if (!frozen_wire && graphics_producer && std::find(cap.begin(), cap.end(), op) == cap.end()) return false;
    }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION || NW09_FORCE_STATEFUL_PACKAGE_MODEL
    if (!package.history.empty() || !package.release_checkpoints.empty()) return false;
#endif
    RetainedResources resources;
    RetainedRoots roots;
    RetainedShaders shaders;
    std::set<std::uint32_t> owned_resources, owned_roots, owned_shaders;
    for (const auto& r : package.resources) {
        if (!r.resource_id || !resources.emplace(r.resource_id, &r).second) return false;
        if (IsRetainedFamily(r.pass_family)) owned_resources.insert(r.resource_id);
    }
    for (const auto& r : package.root_signatures) {
        if (!r.root_signature_id || !roots.emplace(r.root_signature_id, &r).second) return false;
        if (IsRetainedFamily(r.family)) owned_roots.insert(r.root_signature_id);
    }
    for (const auto& s : package.shaders) {
        if (!s.shader_id || !shaders.emplace(s.shader_id, &s).second) return false;
        if (IsRetainedFamily(s.family)) owned_shaders.insert(s.shader_id);
    }
    auto alias = [&](std::uint32_t id, std::string_view name, std::string_view usage, std::string_view format) {
        if (!resources.count(id)) return false;
        const auto r = resources.at(id);
        return r->name == name && r->kind == "buffer" && r->usage == usage && r->format == format &&
            r->pass_family == "compute.math_noise" && !r->binding_slot && !r->binding_space && !r->flags &&
            !r->width && !r->height && !r->depth && r->array_size == 1u && r->mip_levels == 1u;
    };
    if (!alias(1u, "params", "cbv", "DXGI_FORMAT_R32G32B32A32_FLOAT") || resources.at(1u)->size_bytes != 64u ||
        !alias(2u, "output", "uav", "DXGI_FORMAT_R32_UINT") || package.parameters.empty()) return false;
    const auto& time = package.parameters.front();
    if (time.parameter_id != 1u || time.name != "time" || time.type != "uint" || time.phase != "frame" ||
        time.component_count != 1u || time.value.size() != 4u || ReadU32(time.value.data()) || time.timeline_start_frame ||
        time.timeline_end_frame || time.timeline_step || time.timeline_interpolation != "none") return false;
    struct Table {
        std::uint32_t version;
        std::vector<RetainedRow> rows;
        RetainedImageShape image;
        RetainedSampledShape maps;
        RetainedSurfaceShape surfaces;
        RetainedCompositionShape composition;
        RetainedV12Shape v12;
    };
    std::map<std::uint32_t, Table> tables;
    for (const auto& parameter : package.parameters) {
        if (!IsRetainedDrawsType(parameter.type)) continue;
        std::uint32_t table = 0u;
        std::vector<RetainedRow> rows;
        RetainedImageShape image;
        RetainedSampledShape maps;
        RetainedSurfaceShape surfaces;
        RetainedCompositionShape composition;
        RetainedV12Shape v12;
        const auto version = parameter.type == kRetainedDrawsTypeV12 ? 12u : (parameter.type == kRetainedDrawsTypeV10 || parameter.type == kRetainedDrawsTypeV11) ? 10u : parameter.type == kRetainedDrawsTypeV9 ? 9u : parameter.type == kRetainedDrawsTypeV8 ? 8u : parameter.type == kRetainedDrawsTypeV7 ? 7u : parameter.type == kRetainedDrawsTypeV6 ? 6u : parameter.type == kRetainedDrawsTypeV5 ? 5u : parameter.type == kRetainedDrawsTypeV4 ? 4u : parameter.type == kRetainedDrawsTypeV3 ? 3u : parameter.type == kRetainedDrawsTypeV2 ? 2u : 1u;
        if (!ReadRetainedRows(parameter, table, rows, &image, &maps) || std::count_if(package.parameters.begin(), package.parameters.end(),
            [&](const auto& p) { return p.name == parameter.name; }) != 1 ||
            (version == 7u && !ReadRetainedSurfaceHeader(parameter, surfaces)) ||
            ((version == 8u || version == 9u || version == 10u) && !ReadRetainedCompositionHeader(parameter, composition)) ||
            (version == 12u && !ReadRetainedV12Header(parameter, v12)) ||
            !tables.emplace(table, Table{version, std::move(rows), image, maps, surfaces, composition, std::move(v12)}).second) return false;
    }
    if (tables.empty()) return false;
    std::map<std::uint32_t, RetainedRecipeBank> recipes;
    std::map<std::uint32_t, RetainedCompositionRecipes> composition_recipes;
    std::set<std::uint32_t> recipe_ids;
    std::map<std::uint32_t,RetainedCompositionShape> shell_owners;
    if(!ReadRetainedShellImageBindings(package,shell_owners))return false;
    for(const auto& [owner,shape]:shell_owners) {
        if(!tables.count(owner) || tables.at(owner).version!=10u ||
           !recipe_ids.insert(shape.shell_resource).second || !recipe_ids.insert(shape.dots_resource).second ||
           (shape.spatial_resource && !recipe_ids.insert(shape.spatial_resource).second))return false;
        tables.at(owner).composition=shape;
    }
    for (const auto& parameter : package.parameters) {
        if (!IsRetainedGeometryRecipeType(parameter.type)) continue;
        RetainedRecipe recipe;
        if (parameter.value.size() < 32u) return false;
        const auto owner = tables.find(ReadU32(parameter.value.data() + 16u));
        if (owner == tables.end()) return false;
        const auto version = owner->second.version;
        const bool composition = version == 8u || version == 9u || version == 10u;
        const RetainedRecipeOwnerContext context{owner->first, owner->second.composition.geometry_count};
        if ((version != 2u && version != 4u && version != 6u && version != 7u && !composition) ||
            (parameter.type == kRetainedDeformedRecipeType && version != 6u && !composition) ||
            !ReadRetainedRecipe(parameter, recipe, version == 6u || version == 7u || composition,
                                composition ? &context : nullptr) ||
            !resources.count(recipe.resource) || !IsRetainedGeometryRecipeResource(*resources.at(recipe.resource)) ||
            (composition && resources.at(recipe.resource)->pass_family != (version == 10u ? kRetainedInitV10 : version == 9u ? kRetainedInitV9 : kRetainedInitV8)) ||
            resources.at(recipe.resource)->size_bytes != parameter.value.size() || !recipe_ids.insert(recipe.resource).second ||
            std::count_if(package.parameters.begin(), package.parameters.end(),
                [&](const auto& p) { return p.name == parameter.name; }) != 1) return false;
        auto& target = composition ? composition_recipes[recipe.table][recipe.ordinal] :
            recipe.role == 2u ? recipes[recipe.table].receiver : recipes[recipe.table].producers[recipe.ordinal];
        if (target.resource) return false;
        target = recipe;
    }
    std::map<std::uint32_t, RetainedSurfacePrototypes> prototypes;
    for (const auto& parameter : package.parameters) {
        if (parameter.type != kRetainedPrototypeRecipeType) continue;
        RetainedPrototypeRecipeBinding packet;
        if (!ReadRetainedPrototypeRecipe(parameter.value.data(), parameter.value.size(), &packet, nullptr) ||
            !tables.count(packet.owner) || tables.at(packet.owner).version != 7u || !parameter.parameter_id ||
            parameter.name != "nw.buffer.init." + std::to_string(parameter.parameter_id) ||
            parameter.phase != "initialization" || parameter.timeline_start_frame || parameter.timeline_end_frame ||
            parameter.timeline_step || parameter.timeline_interpolation != "none" ||
            parameter.component_count * 4ull != parameter.value.size() ||
            !resources.count(parameter.parameter_id) || !IsRetainedPrototypeRecipeResource(*resources.at(parameter.parameter_id)) ||
            resources.at(parameter.parameter_id)->size_bytes != parameter.value.size() || !recipe_ids.insert(parameter.parameter_id).second ||
            std::count_if(package.parameters.begin(), package.parameters.end(),
                [&](const auto& p) { return p.name == parameter.name; }) != 1) return false;
        auto& slot = prototypes[packet.owner][packet.ordinal - 2u];
        if (slot.resource) return false;
        slot = {packet, parameter.parameter_id};
    }
    std::map<std::uint32_t, RetainedV12Sidecars> new_recipes;
    for (auto& [table, record] : tables)
        if (record.version == 12u && !ReadRetainedV12Sidecars(package,record.v12,new_recipes[table],resources,recipe_ids)) return false;
    for (const auto& parameter : package.parameters)
        if (RetainedV12PayloadLimit(parameter.type) && !recipe_ids.count(parameter.parameter_id)) return false;
    std::map<std::uint32_t, std::size_t> uploads;
    const auto& init = package.initialization;
    const auto& frame = package.frame;
    for (std::size_t i = 0u; i < init.size(); ++i) {
        const auto& op = init[i];
        if (op.opcode == "init.upload_resource" && !op.operands.empty() &&
            (tables.count(op.operands[0].u32) || recipe_ids.count(op.operands[0].u32))) {
            if (!RasterSignature(op, op.opcode, {T::ResourceRef}) || !uploads.emplace(op.operands[0].u32, i).second) return false;
        }
    }
    RetainedCreation cr;
    if (!RetainedCreations(init, cr)) return false;
    std::vector<std::size_t> cue_starts;
    for (std::size_t i = 0u; i < frame.size(); ++i) if (frame[i].opcode == "frame.select_cue") cue_starts.push_back(i);
    std::vector<std::pair<std::size_t, std::size_t>> candidates;
    if (cue_starts.empty()) {
        if (frame.empty() || !RasterExact(frame.back(), "frame.present", {{T::ResourceRef, 2u}})) return false;
        candidates.emplace_back(0u, frame.size() - 1u);
    } else {
        if (cue_starts.front()) return false;
        for (std::size_t i = 0u; i < cue_starts.size(); ++i) {
            const auto past = i + 1u < cue_starts.size() ? cue_starts[i + 1u] : frame.size();
            if (past < cue_starts[i] + 9u) return false;
            candidates.emplace_back(cue_starts[i] + 1u, past - 8u);
        }
    }
    for (const auto& [table, record] : tables) {
        const auto& rows = record.rows;
        const auto recipes_found = recipes.find(table);
        const auto bank_recipes = recipes_found == recipes.end() ? nullptr : &recipes_found->second;
        if (!uploads.count(table) || !cr.resources.count(table) || cr.resources.at(table) >= uploads.at(table)) return false;
        RetainedProgram p{resources, roots, shaders, record.version, {}};
        std::vector<RetainedProducer> producers;
        std::uint32_t fragments = 0u, attenuation = 0u, attributes = 0u;
        std::size_t first = 0u;
        const bool static_bank = record.version == 3u || record.version == 5u;
        const bool composition_bank = record.version == 8u || record.version == 9u || record.version == 10u;
        RetainedSurfaceIds surface_ids;
        RetainedV12Live live;
        if (record.version == 12u) {
            if (!RetainedV12Init(package,p,record.v12,new_recipes.at(table),rows,cr,uploads,first,live)) return false;
        } else if (composition_bank) {
            if (!composition_recipes.count(table) ||
                !RetainedCompositionRows(p, table, rows, record.composition, composition_recipes.at(table), surface_ids) ||
                !RetainedCompositionInit(package, p, table, rows, record.composition, surface_ids,
                                         cr, uploads, first, attenuation)) return false;
        } else if (record.version == 7u) {
            if (!bank_recipes || !prototypes.count(table) ||
                !RetainedSurfaceRows(p, table, rows, record.surfaces, *bank_recipes, prototypes.at(table), surface_ids) ||
                !RetainedSurfaceInit(package, p, table, rows, record.surfaces, prototypes.at(table), surface_ids,
                                     cr, uploads, first, attenuation)) return false;
        } else if (record.version == 6u) {
            if (!bank_recipes || !RetainedGroupRows(p, table, rows, record.maps.caster_mask, *bank_recipes) ||
                !RetainedStaticInit(package, p, table, rows, record.image, uploads.at(table), first, attenuation,
                                    &record.maps, bank_recipes) ||
                !ClaimRetainedRecipes(p, *bank_recipes, producers, fragments, rows, cr, uploads, first)) return false;
        } else if (static_bank) {
            if (!RetainedStaticRows(p, table, rows) ||
                !RetainedStaticInit(package, p, table, rows, record.image, uploads.at(table), first, attenuation)) return false;
        } else if (!RetainedMeshRows(p, table, rows, producers, fragments, &record.maps) ||
                   !RetainedInitProgram(package, p, table, rows, producers, fragments, uploads.at(table), first,
                                        attenuation, attributes, &record.maps, bank_recipes) ||
                   (bank_recipes && !ClaimRetainedRecipes(p, *bank_recipes, producers, fragments, rows, cr, uploads, first))) return false;
        const auto anchor = record.version == 12u ? 0u : composition_bank ? 6u * std::popcount(record.composition.shadow_mask) * std::popcount(record.composition.caster_mask) :
            record.version == 7u ? 6u * std::popcount(record.surfaces.shadow_mask) * std::popcount(record.surfaces.caster_mask) : record.version == 6u ? rows.size() - 8u : static_bank ? 0u : producers.back().end;
        const auto first_args = rows[anchor].arguments;
        std::vector<std::pair<std::size_t, std::size_t>> bodies;
        for (const auto& [a, b] : candidates) {
            if (std::any_of(frame.begin() + a, frame.begin() + b, [&](const auto& op) {
                return RasterExact(op, "frame.execute_indirect", {{T::ResourceRef, first_args}, {T::U32, 1u}});
            })) bodies.emplace_back(a, b);
        }
        if (bodies.empty()) return false;
        const auto [begin, end] = bodies.front();
        const auto extra_post_roots = record.version == 2u || record.version == 4u ? producers.size() - 1u : 0u;
        if (record.version == 12u) {
            if (!RetainedV12Frame(package,p,record.v12,new_recipes.at(table),rows,live,begin,end)) return false;
        } else if (composition_bank) {
            if (!RetainedCompositionFrame(frame, p, rows, record.composition, surface_ids, attenuation, begin, end)) return false;
        } else if (record.version == 7u) {
            if (!RetainedSurfaceFrame(frame, p, rows, record.surfaces, surface_ids, attenuation, begin, end)) return false;
        } else if (record.version == 6u) {
            if (!RetainedStaticFrame(frame, p, rows, attenuation, begin, end) ||
                p.proof.resources.size() != 27u + rows.size() ||
                p.proof.roots.size() != (record.maps.caster_mask ? 12u : 11u)) return false;
        } else if (static_bank) {
            if (!RetainedStaticFrame(frame, p, rows, attenuation, begin, end) ||
                p.proof.resources.size() != 38u || p.proof.roots.size() != 10u) return false;
        } else {
            if (!RetainedFrameProgram(frame, p, rows, producers, fragments, attenuation, attributes, begin, end)) return false;
            auto resource_count = 21u + rows.size() + 6u * producers.size();
            if (bank_recipes) resource_count += producers.size() + 1u;
            auto root_count = 10u + 4u * producers.size() + extra_post_roots;
            if (record.version == 4u) {
                const auto map_count = (record.maps.map_mask & 1u) + ((record.maps.map_mask >> 1u) & 1u);
                if (bank_recipes && map_count != 1u) return false;
                resource_count += 3u * map_count;
                root_count += 2u * map_count;
                root_count -= static_cast<std::size_t>(std::count_if(producers.begin(), producers.end(),
                    [](const auto& producer) { return producer.root == 0u; }));
            }
            if (p.proof.resources.size() != resource_count || p.proof.roots.size() != root_count) return false;
        }
        if (!RetainedCheckCreations(init, p, cr, rows, first)) return false;
        for (const auto id : p.proof.resources) if (!proof.resources.insert(id).second) return false;
        for (const auto id : p.proof.roots) if (!proof.roots.insert(id).second) return false;
        for (const auto id : p.proof.shaders) if (!proof.shaders.insert(id).second) return false;
        for (const auto i : p.proof.initialization) if (!proof.initialization.insert(i).second) return false;
        proof.bindings.insert(p.proof.bindings.begin(), p.proof.bindings.end());
        for (const auto& [a, b] : bodies) {
            if (b - a != end - begin || !proof.bodies.emplace(a, b).second) return false;
            for (std::size_t j = 0u; j < b - a; ++j) if (!RasterSame(frame[a + j], frame[begin + j])) return false;
        }
    }
    if (proof.resources != owned_resources || proof.roots != owned_roots || proof.shaders != owned_shaders) return false;
    auto touches = [&](const Instruction& op) {
        if (IsRetainedInitGraphics(op.opcode)) return true;
        for (const auto& a : op.operands) {
            if ((a.type == T::ResourceRef && owned_resources.count(a.u32)) ||
                (a.type == T::RootSignatureRef && owned_roots.count(a.u32)) ||
                (a.type == T::ShaderRef && owned_shaders.count(a.u32))) return true;
        }
        return false;
    };
    for (std::size_t i = 0u; i < init.size(); ++i) {
        if (proof.initialization.count(i)) continue;
        if (touches(init[i]) || (cue_starts.empty() && (!RasterSignature(init[i], "init.create_resource", {T::ResourceRef}) ||
            (init[i].operands[0].u32 != 1u && init[i].operands[0].u32 != 2u)))) return false;
    }
    std::set<std::size_t> owned_frame;
    for (const auto& [a, b] : proof.bodies) for (auto i = a; i < b; ++i) owned_frame.insert(i);
    for (std::size_t i = 0u; i < frame.size(); ++i) if (!owned_frame.count(i) && touches(frame[i])) return false;
    return !cue_starts.empty() || (tables.size() == 1u && resources.size() == owned_resources.size() + 2u &&
                                  roots.size() == owned_roots.size() && shaders.size() == owned_shaders.size());
}
