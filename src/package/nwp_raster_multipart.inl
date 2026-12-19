// Included with the raster ownership parser. This version admits only the
// typed multipart producer and frame program, sharing the v1 envelope.
constexpr std::uint32_t kInstanceSlot = 9u;
constexpr std::uint32_t kArgumentSlot = 17u;
constexpr std::uint32_t kImageSlot = 25u;
constexpr std::uint32_t kMaxRasterImageSide = 1024u;

using RasterResources = std::map<std::uint32_t, const ResourceDescriptor*>;
using RasterRoots = std::map<std::uint32_t, const RootSignatureRecord*>;
using RasterShaders = std::map<std::uint32_t, const ShaderRecord*>;

struct RasterPipeline {
    std::uint32_t pixel, root, color, depth, state;
};

struct RasterInitBlock {
    std::size_t start;
    std::uint32_t root;
    std::vector<std::uint32_t> bound;
    std::uint32_t shader, groups;
};

struct RasterPart {
    std::uint32_t part, arguments, vertex, index;
    std::uint32_t first_index, index_count, first_vertex, vertex_count;
    std::uint32_t instance, first_instance, instance_count, vs;
    std::uint32_t ps, root, material, reserved;
};

#include "nwp_raster_skin.inl"
#include "nwp_raster_hierarchy.inl"

struct RasterSourceDraw {
    std::uint32_t owner, image, slice, first, count;
};

constexpr RasterSourceDraw SourceDraw(std::uint32_t row) {
    if (row < 12u) {
        const auto rank = row / 4u, owner = (row / 2u) % 2u;
        return {owner, owner*2u + row%2u, rank*2u + owner, rank, 1u};
    }
    if (row < 14u) return {row-10u, 4u, row-6u, 0u, 72u};
    return {4u, row-9u, 8u, 0u, 1u};
}

constexpr std::array<std::uint32_t, 9u> kRasterSourceFirstRows{0u, 2u, 4u, 6u, 8u, 10u, 12u, 13u, 14u};

bool ReadRasterPartTable(const ParameterRecord& parameter, std::uint32_t& table,
                         std::vector<RasterPart>& parts) {
    if (IsRasterHierarchyPartsType(parameter.type)) {
        RasterHierarchyTable hierarchy;
        if (!ReadRasterHierarchyTable(parameter,hierarchy)) return false;
        table = hierarchy.header[3]; parts = std::move(hierarchy.parts);
        return true;
    }
    const auto& value = parameter.value;
    const bool cage = parameter.type == kRasterCagePartsType;
    const bool generated = parameter.type == kRasterGeneratedPartsType;
    const bool ordered = parameter.type == kRasterSourcePartsType;
    const bool grouped = cage || generated || parameter.type == kRasterGroupedPartsType;
    if (!IsRasterPartsType(parameter.type) || value.size() < 16u ||
        ReadU32(value.data()) != (ordered ? 0x36545052u : generated ? 0x35545052u : cage ? 0x34545052u : grouped ? 0x33545052u : 0x32545052u) ||
        ReadU32(value.data() + 4u) != 1u) return false;
    const auto count = ReadU32(value.data() + 8u);
    table = ReadU32(value.data() + 12u);
    if (!table || !count || (ordered ? count != kRasterSourceRows || parameter.parameter_id != table : count > 8u) ||
        (grouped && (count < (generated ? 3u : 2u) || count > (generated ? 6u : 4u) || parameter.parameter_id != table)) ||
        value.size() != 16u + 64u * count ||
        parameter.name != "nw.buffer.init." + std::to_string(table) || parameter.phase != "initialization" ||
        parameter.component_count != value.size() / 4u || parameter.timeline_start_frame || parameter.timeline_end_frame ||
        parameter.timeline_step || parameter.timeline_interpolation != "none") return false;
    for (std::uint32_t row = 0u; row < count; ++row) {
        std::array<std::uint32_t, 16u> words;
        for (std::size_t i = 0u; i < words.size(); ++i) words[i] = ReadU32(value.data() + 16u + 64u * row + 4u * i);
        parts.push_back({words[0], words[1], words[2], words[3], words[4], words[5], words[6], words[7],
                         words[8], words[9], words[10], words[11], words[12], words[13], words[14], words[15]});
    }
    if (ordered) {
        for (std::uint32_t i = 0u; i < count; ++i)
            if (parts[i].reserved != SourceDraw(i).owner) return false;
    } else if (grouped) {
        std::array<std::uint32_t, 3u> groups{};
        std::uint32_t previous = 0u;
        for (const auto& part : parts) {
            if (part.reserved > (generated ? 2u : 1u) || part.reserved < previous || ++groups[part.reserved] > 2u) return false;
            previous = part.reserved;
        }
        if (!groups[0] || !groups[1] || (generated && !groups[2])) return false;
    }
    return true;
}

// A finite, normal binary32 number is mantissa * 2^(exponent - 150).
// Sum all three squares in units of 2^-298 so that even a tiny third lane
// above the upper endpoint cannot disappear into host rounding.
bool CageUnitNormal(const std::uint8_t* normal) {
    std::array<std::uint64_t, 5u> sum{};
    auto add = [&](std::size_t word, std::uint64_t value) {
        while (value && word < sum.size()) {
            sum[word] += value;
            value = sum[word++] < value ? 1u : 0u;
        }
    };
    for (std::size_t i = 0u; i < 3u; ++i) {
        const auto magnitude = ReadU32(normal + 4u*i) & 0x7fffffffu;
        if (!magnitude) continue;
        const auto exponent = magnitude >> 23u;
        if (!exponent || exponent > 127u) return false;
        const std::uint64_t mantissa = (magnitude & 0x7fffffu) | 0x800000u;
        const auto square = mantissa * mantissa;
        const auto shift = 2u * (exponent - 1u);
        const auto lane = shift / 64u, bits = shift % 64u;
        add(lane, square << bits);
        if (bits) add(lane + 1u, square >> (64u - bits));
    }
    // No carry out of word four is possible (each absolute lane is < 2).
    constexpr auto one = 1ull << 42u, tolerance = 1ull << 22u;
    return sum[4] >= one - tolerance && (sum[4] < one + tolerance ||
        (sum[4] == one + tolerance && !(sum[0] | sum[1] | sum[2] | sum[3])));
}

bool CageVertexFields(const std::vector<std::uint8_t>& vertices) {
    for (std::size_t offset = 0u; offset < vertices.size(); offset += 32u) {
        const auto row = vertices.data() + offset;
        for (std::size_t lane = 0u; lane < 8u; ++lane) {
            const auto bits = ReadU32(row + 4u*lane);
            const auto magnitude = bits & 0x7fffffffu;
            // Monotone unsigned encodings of |x| up to 64 (XYZ), 32 (UV).
            if ((bits && magnitude < 0x00800000u) ||
                magnitude > (lane < 3u ? 0x42800000u : 0x42000000u)) return false;
        }
        if (!CageUnitNormal(row + 12u)) return false;
    }
    return true;
}

bool CageTriangles(const std::vector<std::uint8_t>& indices, std::uint32_t count) {
    for (std::size_t i = 0u; i < indices.size(); i += 12u) {
        const auto data = indices.data() + i;
        const auto a = ReadU32(data), b = ReadU32(data + 4u), c = ReadU32(data + 8u);
        if (a >= count || b >= count || c >= count || a == b || b == c || c == a) return false;
    }
    return true;
}

// The authenticated frozen specialization omits the general validator.
// Share the raw IA bank checks with it, before any GPU allocation. Resolve
// IDs through the table so equal-sized banks and parameter order are harmless.
bool ValidateRasterGeometryBanks(const Package& package,
                                 std::map<std::uint32_t,RasterSkinClock>* clocks = nullptr) {
    using T = OperandType;
    if (std::none_of(package.parameters.begin(), package.parameters.end(), [](const auto& p) {
            return IsRasterCagePayload(p.type) || IsRasterSkinPayload(p.type) || p.type == kRasterCagePartsType ||
                   p.type == kRasterSourcePartsType || IsRasterHierarchyPartsType(p.type);
        })) return std::none_of(package.resources.begin(), package.resources.end(),
            [](const auto& r) { return !RasterCagePayloadType(r).empty() || !RasterSkinPayloadType(r).empty(); });

    RasterResources resources;
    std::set<std::uint32_t> raw, skin_raw, owned, created;
    std::map<std::uint32_t, const ParameterRecord*> params;
    std::set<std::string_view> names;
    std::uint64_t total = 0u;
    for (const auto& r : package.resources) {
        if (!r.resource_id || !resources.emplace(r.resource_id, &r).second) return false;
        if (!RasterCagePayloadType(r).empty()) {
            if (!RasterCageDescriptorShape(r)) return false;
            raw.insert(r.resource_id);
        } else if (!RasterSkinPayloadType(r).empty()) {
            if (!RasterSkinDescriptorShape(r)) return false;
            skin_raw.insert(r.resource_id);
        }
    }
    for (const auto& p : package.parameters) {
        if (!params.emplace(p.parameter_id, &p).second || !names.insert(p.name).second) return false;
        const bool skin_payload = IsRasterSkinPayload(p.type);
        if (!skin_payload && !IsRasterCagePayload(p.type)) continue;
        if (!(skin_payload ? skin_raw : raw).count(p.parameter_id)) return false;
        const auto& r = *resources.at(p.parameter_id);
        if (p.type != (skin_payload ? RasterSkinPayloadType(r) : RasterCagePayloadType(r)) ||
            p.name != "nw.buffer.init." + std::to_string(p.parameter_id) ||
            p.phase != "initialization" || p.value.size() != r.size_bytes || p.component_count != r.size_bytes / 4u ||
            p.timeline_start_frame || p.timeline_end_frame || p.timeline_step || p.timeline_interpolation != "none") return false;
        total += p.value.size();
        if (total > kMaxRasterGeometryBytes) return false;
    }
    std::map<std::uint32_t, std::size_t> uploads;
    for (std::size_t i = 0u; i < package.initialization.size(); ++i) {
        const auto& op = package.initialization[i];
        for (const auto& a : op.operands) {
            if (a.type != T::ResourceRef || !params.count(a.u32)) continue;
            const auto type = std::string_view(params.at(a.u32)->type);
            const bool cage_table = type == kRasterCagePartsType || type == kRasterSourcePartsType || IsRasterHierarchyPartsType(type);
            if (!IsRasterCagePayload(type) && !IsRasterSkinPayload(type) && !cage_table) continue;
            if (op.opcode == "init.create_resource") {
                if (!RasterSignature(op, op.opcode, {T::ResourceRef}) || !created.insert(a.u32).second) return false;
            } else if (op.opcode == "init.upload_resource") {
                if (!RasterSignature(op, op.opcode, {T::ResourceRef}) || !created.count(a.u32) ||
                    !uploads.emplace(a.u32, i).second) return false;
            } else if (!cage_table || op.opcode != "init.set_descriptor_table" ||
                       !uploads.count(a.u32)) return false;
        }
    }
    auto prove_pair = [&](const RasterPart& primary, std::size_t after) -> std::optional<std::size_t> {
        const auto vertex = primary.vertex, index = primary.index;
        if (!raw.count(vertex) || !raw.count(index) || !owned.insert(vertex).second || !owned.insert(index).second ||
            !params.count(vertex) || !params.count(index) || params.at(vertex)->type != kRasterCageVerticesType ||
            params.at(index)->type != kRasterCageIndicesType || !uploads.count(vertex) || !uploads.count(index) ||
            after >= uploads.at(vertex) || uploads.at(vertex) >= uploads.at(index) ||
            primary.first_vertex || primary.first_index || primary.vertex_count != resources.at(vertex)->size_bytes / 32u ||
            primary.index_count != resources.at(index)->size_bytes / 4u || !CageVertexFields(params.at(vertex)->value) ||
            !CageTriangles(params.at(index)->value, primary.vertex_count)) return {};
        return uploads.at(index);
    };
    for (const auto& p : package.parameters) {
        if (IsRasterHierarchyPartsType(p.type)) {
            RasterHierarchyTable hierarchy;
            if (!ReadRasterHierarchyTable(p,hierarchy) || !resources.count(p.parameter_id) ||
                !RasterHierarchyTableShape(*resources.at(p.parameter_id),p.type) ||
                resources.at(p.parameter_id)->size_bytes != p.value.size() ||
                !uploads.count(p.parameter_id)) return false;
            auto previous_upload = uploads.at(p.parameter_id);
            for (const auto& proto : hierarchy.directory[0]) {
                if (proto[5] == 1u) {
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
                    (void)clocks;
                    return false;
#else
                    if (!clocks) return false;
                    const auto& skin = *hierarchy.skin;
                    const auto vertex = proto[1], index = proto[2];
                    const auto no_upload = [&](std::uint32_t id, std::uint32_t slot, std::uint64_t size) {
                        if (!resources.count(id) || params.count(id) || names.count("nw.buffer.init."+std::to_string(id))) return false;
                        const auto& r = *resources.at(id);
                        return r.pass_family == kRasterSkinFamily && r.binding_slot == slot &&
                            RasterSkinDescriptorShape(r) && r.size_bytes == size;
                    };
                    if (!no_upload(vertex,2u,32u*skin.counts.Vertices()) ||
                        !no_upload(skin.scratch,1u,4u*skin.counts.ScratchWords()) ||
                        !skin_raw.count(skin.recipe) || !skin_raw.count(index) || !params.count(skin.recipe) ||
                        !params.count(index) || !owned.insert(skin.recipe).second || !owned.insert(index).second ||
                        params.at(skin.recipe)->type != kRasterSkinRecipeType || params.at(index)->type != kRasterSkinIndicesType ||
                        !uploads.count(skin.recipe) || !uploads.count(index) ||
                        previous_upload >= uploads.at(skin.recipe) || uploads.at(skin.recipe) >= uploads.at(index)) return false;
                    RasterSkinClock clock{};
                    if (!ReadRasterSkinRecipe(*params.at(skin.recipe),*params.at(index),skin.counts,clock) ||
                        !clocks->emplace(p.parameter_id,clock).second) return false;
                    previous_upload = uploads.at(index);
                    continue;
#endif
                }
                RasterPart primary{};
                primary.vertex = proto[1]; primary.index = proto[2]; primary.vertex_count = proto[3]; primary.index_count = proto[4];
                const auto received = prove_pair(primary,previous_upload);
                if (!received) return false;
                previous_upload = *received;
            }
            continue;
        }
        const bool ordered = p.type == kRasterSourcePartsType;
        if (p.type != kRasterCagePartsType && !ordered) continue;
        std::uint32_t table = 0u;
        std::vector<RasterPart> rows;
        if (!ReadRasterPartTable(p, table, rows) || !resources.count(table) ||
            !(ordered ? RasterSourceDescriptorShape(*resources.at(table)) : RasterGroupedDescriptorShape(*resources.at(table))) ||
            resources.at(table)->binding_slot != 8u ||
            p.value.size() != resources.at(table)->size_bytes || !uploads.count(table)) return false;
        const auto& primary = rows.front();
        const auto last = prove_pair(primary, uploads.at(table));
        if (!last) return false;
        if (ordered) {
            if (!prove_pair(rows[2], *last)) return false;
            for (const auto& row : rows) {
                if (row.reserved >= 2u) {
                    if (raw.count(row.vertex) || raw.count(row.index)) return false;
                    continue;
                }
                const auto& owner = rows[2u*row.reserved];
                if (row.vertex != owner.vertex || row.index != owner.index || row.first_vertex || row.first_index ||
                    row.vertex_count != owner.vertex_count || row.index_count != owner.index_count) return false;
            }
            continue;
        }
        const auto& auxiliary = *std::find_if(rows.begin(), rows.end(), [](const auto& r) { return r.reserved == 1u; });
        if (!resources.count(auxiliary.vertex) || !resources.count(auxiliary.index)) return false;
        const auto& room_vertices = *resources.at(auxiliary.vertex);
        const auto& room_indices = *resources.at(auxiliary.index);
        if (!RasterGroupedDescriptorShape(room_vertices) || room_vertices.binding_slot != 3u ||
            !RasterGroupedDescriptorShape(room_indices) || room_indices.binding_slot != 4u) return false;
        for (const auto& row : rows) {
            const auto& group = row.reserved ? auxiliary : primary;
            if (row.first_vertex || row.first_index || row.vertex != group.vertex || row.index != group.index ||
                row.vertex_count != resources.at(group.vertex)->size_bytes / 32u ||
                row.index_count != resources.at(group.index)->size_bytes / 4u) return false;
        }
    }
    for (const auto& op : package.frame) for (const auto& a : op.operands) {
        if (a.type == T::ResourceRef && raw.count(a.u32) && op.opcode != "frame.set_indexed_mesh") return false;
    }
    raw.insert(skin_raw.begin(),skin_raw.end());
    return !raw.empty() && owned == raw;
}

bool RasterSourceFrame(const std::vector<Instruction>& frame, std::size_t begin, std::size_t end,
                       std::uint32_t color, std::uint32_t depth, const std::vector<RasterPart>& parts,
                       const RasterResources& resources, const RasterRoots& roots,
                       const std::map<std::uint32_t, RasterPipeline>& pipelines, RasterOwnership& proof,
                       std::set<std::uint32_t>& draw_roots, std::set<std::uint32_t>& draw_shaders,
                       std::set<std::uint32_t>& owned, std::vector<std::uint32_t>& images, std::size_t& pos) {
    using T = RasterType;
    auto storage = [&](std::uint32_t id, std::uint32_t slot, bool (*shape)(const ResourceDescriptor&)) {
        return resources.count(id) && resources.at(id)->binding_slot == slot && shape(*resources.at(id));
    };
    std::array<std::uint32_t, 9u> args{};
    std::array<std::uint32_t, 7u> material{};
    std::array<std::uint32_t, 3u> banks{};
    std::array<const RasterPart*, 5u> owners{};
    std::pair<std::uint32_t, std::uint32_t> mesh{};
    pos = 3u;
    auto at = [&](std::size_t n) -> const Instruction& {return frame[begin+n];};
    for (std::uint32_t i = 0u; i < parts.size(); ++i) {
        const auto& row = parts[i];
        const auto spec = SourceDraw(i);
        const bool cage = spec.owner < 2u;
        const auto bank = cage ? 0u : spec.owner < 4u ? 1u : 2u;
        const auto check = cage ? RasterCageDescriptorShape : RasterGeneratedDescriptorShape;
        const auto pipeline = pipelines.find(row.vs);
        if (!owners[spec.owner]) owners[spec.owner] = &row;
        const auto& owner = *owners[spec.owner];
        if (row.part != i || row.first_vertex || row.first_index || row.first_instance != spec.first || row.instance_count != spec.count ||
            !row.vertex_count || !row.index_count || row.index_count%3u ||
            row.vertex != owner.vertex || row.index != owner.index || row.vertex_count != owner.vertex_count || row.index_count != owner.index_count ||
            !storage(row.vertex, cage ? 29u : 3u, check) || !storage(row.index, cage ? 30u : 4u, check) ||
            resources.at(row.vertex)->size_bytes != 32ull*row.vertex_count || resources.at(row.index)->size_bytes != 4ull*row.index_count ||
            !storage(row.instance, 9u+bank, RasterSourceDescriptorShape) || !storage(row.arguments, 17u+spec.slice, RasterSourceDescriptorShape) ||
            !storage(row.material, 32u+spec.image, RasterSourceDescriptorShape) || pipeline == pipelines.end() ||
            pipeline->second.pixel != row.ps || pipeline->second.root != row.root ||
            pipeline->second.color != color || pipeline->second.depth != depth ||
            !draw_roots.insert(row.root).second || !draw_shaders.insert(row.vs).second || !draw_shaders.insert(row.ps).second ||
            !RasterRoot(*roots.at(row.root), kRasterSurface, {{"time", "cbv", 0u}, {"material", "srv", 0u}, {"instance", "srv", 2u}}, 4u)) return false;
        for (auto [entry, id] : {std::pair{&args[spec.slice], row.arguments}, std::pair{&material[spec.image], row.material},
                                 std::pair{&banks[bank], row.instance}}) {
            if (*entry && *entry != id) return false;
            *entry = id;
        }
        const auto pair = std::pair{row.vertex, row.index};
        if (end-begin < pos+6u+(pair != mesh ? 1u : 0u)) return false;
        if (pair != mesh) {
            if (!RasterExact(at(pos++), "frame.set_indexed_mesh", {{T::ResourceRef, row.vertex}, {T::ResourceRef, row.index}})) return false;
            mesh = pair;
        }
        if (!RasterExact(at(pos), "frame.set_graphics_root_signature", {{T::RootSignatureRef, row.root}}) ||
            !RasterExact(at(pos+1u), "frame.set_graphics_root_constants", {{T::U32, 0u}, {T::ResourceRef, 1u}, {T::U32, 1u}}) ||
            !RasterExact(at(pos+2u), "frame.set_graphics_descriptor_table", {{T::U32, 1u}, {T::String, 0u, "cbv_srv_uav"}, {T::ResourceRef, row.material}}) ||
            !RasterExact(at(pos+3u), "frame.set_graphics_descriptor_table", {{T::U32, 2u}, {T::String, 0u, "cbv_srv_uav"}, {T::ResourceRef, row.instance}}) ||
            !RasterExact(at(pos+4u), "frame.set_graphics_pipeline", {{T::ShaderRef, row.vs}}) ||
            !RasterExact(at(pos+5u), "frame.execute_indirect", {{T::ResourceRef, row.arguments}, {T::U32, 1u}})) return false;
        proof.bindings.insert({row.root, 0u, 1u});
        proof.bindings.insert({row.root, 1u, row.material});
        proof.bindings.insert({row.root, 2u, row.instance});
        pos += 6u;
    }
    if (owners[2]->vertex != owners[3]->vertex || owners[2]->index != owners[3]->index) return false;
    for (const auto i : {0u, 1u, 2u, 4u}) owned.insert({owners[i]->vertex, owners[i]->index});
    owned.insert(args.begin(), args.end());
    owned.insert(material.begin(), material.end());
    owned.insert(banks.begin(), banks.end());
    images.assign(material.begin(), material.end());
    return owned.size() == 27u && pos < end-begin;
}

const ResourceDescriptor* MultipartStorage(const RasterResources& resources, std::uint32_t id,
                                           std::optional<std::uint32_t> slot = {}) {
    const auto found = resources.find(id);
    if (found == resources.end() || !RasterMultipartDescriptorShape(*found->second) ||
        (slot && *slot != found->second->binding_slot)) return nullptr;
    return found->second;
}

struct MultipartBank {
    std::uint32_t vertex, index, color, depth, table;
    std::vector<RasterPart> parts;
    std::array<std::uint32_t, 3u> masks{};
    std::set<std::uint32_t> resources, roots, shaders;
    std::size_t begin, end;
};

bool MultipartFrame(const std::vector<Instruction>& frame, MultipartBank& bank,
                    const ResourceDescriptor& color, const RasterResources& resources,
                    const RasterRoots& roots, const RasterShaders& shaders,
                    const std::map<std::uint32_t, RasterPipeline>& pipelines, RasterOwnership& proof) {
    using T = RasterType;
    if (bank.end - bank.begin != 13u + 6u * bank.parts.size()) return false;
    const auto vertex = MultipartStorage(resources, bank.vertex, 3u), index = MultipartStorage(resources, bank.index, 4u);
    if (!vertex || !index) return false;
    auto at = [&](std::size_t relative) -> const Instruction& { return frame[bank.begin + relative]; };
    auto table = [&](std::size_t at_index, std::uint32_t parameter, std::uint32_t resource, bool graphics = false) {
        return RasterExact(at(at_index), graphics ? "frame.set_graphics_descriptor_table" : "frame.set_descriptor_table",
                           {{T::U32, parameter}, {T::String, 0u, "cbv_srv_uav"}, {T::ResourceRef, resource}});
    };
    std::vector<std::pair<std::uint64_t, std::uint64_t>> index_ranges, vertex_ranges;
    auto range = [](auto& ranges, std::uint32_t first, std::uint32_t count, std::uint64_t capacity) {
        const auto end = static_cast<std::uint64_t>(first) + count;
        if (!count || end > capacity) return false;
        for (auto [lo, hi] : ranges) if (end > lo && first < hi) return false;
        ranges.emplace_back(first, end);
        return true;
    };
    bank.resources = {bank.color, bank.depth, bank.table};
    for (std::uint32_t i = 0u; i < bank.parts.size(); ++i) {
        const auto& row = bank.parts[i];
        const auto instance = MultipartStorage(resources, row.instance);
        const auto image = MultipartStorage(resources, row.material);
        if (row.part != i || row.reserved || row.vertex != bank.vertex || row.index != bank.index ||
            row.first_index % 3u || row.index_count % 3u ||
            !range(index_ranges, row.first_index, row.index_count, index->size_bytes / 4u) ||
            !range(vertex_ranges, row.first_vertex, row.vertex_count, vertex->size_bytes / 32u) ||
            !MultipartStorage(resources, row.arguments, kArgumentSlot + i) ||
            !instance || instance->binding_slot < kInstanceSlot || instance->binding_slot >= kArgumentSlot ||
            row.first_instance || !row.instance_count || row.instance_count > instance->size_bytes / 80u ||
            !image || image->binding_slot < kImageSlot || image->binding_slot >= kImageSlot + 8u) return false;
        const auto pipeline = pipelines.find(row.vs);
        if (pipeline == pipelines.end()) return false;
        const auto& p = pipeline->second;
        if (p.pixel != row.ps || p.root != row.root || p.color != bank.color || p.depth != bank.depth ||
            (p.state & ~0x30u) != 5u ||
            !RasterRoot(*roots.at(row.root), kRasterSurface,
                        {{"time", "cbv", 0u}, {"material", "srv", 0u}, {"instance", "srv", 1u}}, 2u)) return false;
        const auto pos = 4u + 6u * i;
        if (!RasterExact(at(pos), "frame.set_graphics_root_signature", {{T::RootSignatureRef, row.root}}) ||
            !RasterExact(at(pos + 1u), "frame.set_graphics_root_constants", {{T::U32, 0u}, {T::ResourceRef, 1u}, {T::U32, 1u}}) ||
            !table(pos + 2u, 1u, row.material, true) || !table(pos + 3u, 2u, row.instance, true) ||
            !RasterExact(at(pos + 4u), "frame.set_graphics_pipeline", {{T::ShaderRef, row.vs}}) ||
            !RasterExact(at(pos + 5u), "frame.execute_indirect", {{T::ResourceRef, row.arguments}, {T::U32, 1u}})) return false;
        proof.bindings.insert({row.root, 0u, 1u});
        proof.bindings.insert({row.root, 1u, row.material});
        proof.bindings.insert({row.root, 2u, row.instance});
        bank.roots.insert(row.root);
        bank.shaders.insert(row.vs);
        bank.shaders.insert(row.ps);
    }
    const auto pos = 4u + 6u * bank.parts.size();
    if (!RasterSignature(at(pos), "frame.set_root_signature", {T::RootSignatureRef})) return false;
    const auto output_root = at(pos).operands[0].u32;
    if (!roots.count(output_root) || !RasterRoot(*roots.at(output_root), kRasterOutput,
        {{"time", "cbv", 0u}, {"color", "srv", 0u}, {"mask0", "srv", 1u}, {"mask1", "srv", 2u},
         {"checker", "srv", 3u}, {"output", "uav", 0u}}, 2u) ||
        !RasterExact(at(pos + 1u), "frame.set_root_constants", {{T::U32, 0u}, {T::ResourceRef, 1u}, {T::U32, 1u}}) ||
        !table(pos + 2u, 1u, bank.color)) return false;
    for (std::uint32_t i = 0u; i < bank.masks.size(); ++i) {
        const auto& op = at(pos + 3u + i);
        if (!RasterSignature(op, "frame.set_descriptor_table", {T::U32, T::String, T::ResourceRef})) return false;
        const auto rid = op.operands[2].u32;
        const auto image = MultipartStorage(resources, rid);
        if (!image || image->binding_slot < kImageSlot || image->binding_slot >= kImageSlot + 8u ||
            !table(pos + 3u + i, 2u + i, rid)) return false;
        bank.masks[i] = rid;
        proof.bindings.insert({output_root, 2u + i, rid});
    }
    if (!table(pos + 6u, 5u, 2u) ||
        !RasterExact(at(pos + 7u), "frame.barrier", {{T::U32, 4u}, {T::ResourceRef, 2u}}) ||
        !RasterSignature(at(pos + 8u), "frame.dispatch", {T::U32, T::U32, T::U32, T::ShaderRef})) return false;
    const auto& dispatch = at(pos + 8u).operands;
    const auto output_shader = dispatch[3].u32;
    if (!shaders.count(output_shader) || dispatch[0].u32 != (color.width + 7u) / 8u ||
        dispatch[1].u32 != (color.height + 7u) / 8u || dispatch[2].u32 != 1u ||
        !RasterShader(*shaders.at(output_shader), kRasterOutput, output_root, "RasterOutputCS", "cs_6_0", 8u, 8u, 1u)) return false;
    proof.bindings.insert({output_root, 0u, 1u});
    proof.bindings.insert({output_root, 1u, bank.color});
    proof.bindings.insert({output_root, 5u, 2u});
    bank.roots.insert(output_root);
    bank.shaders.insert(output_shader);
    return true;
}

std::uint64_t RasterGroups(std::uint64_t count, std::uint32_t threads = 64u) {
    return (count + threads - 1u) / threads;
}

std::uint32_t RasterMipPixels(std::uint64_t size, const std::vector<RasterInitBlock>& blocks,
                              std::size_t start, std::size_t end) {
    for (std::uint32_t width = 2u; width <= kMaxRasterImageSide; width *= 2u) {
        for (std::uint32_t height = 2u; height <= kMaxRasterImageSide; height *= 2u) {
            auto w = width, h = height;
            std::uint64_t total = 0u;
            auto at = start;
            while (at < end && blocks[at].groups == RasterGroups(w * h)) {
                total += 4ull * w * h;
                ++at;
                if (w == 1u && h == 1u) {
                    if (at == end && total == size) return width * height;
                    break;
                }
                w = (std::max)(1u, w / 2u);
                h = (std::max)(1u, h / 2u);
            }
        }
    }
    return 0u;
}

bool MultipartInitialization(MultipartBank& bank, std::size_t upload, const std::vector<RasterInitBlock>& blocks,
                             const RasterResources& resources, const RasterRoots& roots, const RasterShaders& shaders,
                             RasterOwnership& proof, std::set<std::size_t>& used_blocks) {
    auto entry = [&](const RasterInitBlock& block) -> std::string_view { return shaders.at(block.shader)->entry_point; };
    // Resolve producers through their actual buffers. Slot numbers alone
    // cannot distinguish the independently relocated banks in a film.
    auto find = [&](std::string_view role, const auto& predicate) -> const RasterInitBlock* {
        const RasterInitBlock* result = nullptr;
        for (const auto& block : blocks) {
            if (entry(block) != role || !predicate(block.bound)) continue;
            if (result) return nullptr;
            result = &block;
        }
        return result;
    };
    const auto mesh = find("RasterMeshCS", [&](const auto& ids) {
        return ids.size() == 4u && ids[2] == bank.vertex && ids[3] == bank.index;
    });
    if (!mesh) return false;
    const auto positions = mesh->bound[0], reduced = mesh->bound[1];
    const auto displace = find("RasterDisplaceCS", [&](const auto& ids) { return ids.size() == 2u && ids[1] == positions; });
    const auto bounds = find("RasterBoundsCS", [&](const auto& ids) { return ids.size() == 2u && ids[0] == positions; });
    if (!displace || !bounds) return false;
    const auto height = displace->bound[0], partial = bounds->bound[1];
    const auto center = find("RasterCenterCS", [&](const auto& ids) { return ids.size() == 2u && ids[0] == partial && ids[1] == reduced; });
    const auto height_store = find("RasterStoreCS", [&](const auto& ids) { return ids.size() == 2u && ids[1] == height; });
    const auto pair_buffer = MultipartStorage(resources, positions, 0u), bounds_buffer = MultipartStorage(resources, partial, 1u);
    const auto height_buffer = MultipartStorage(resources, height, 5u);
    if (!center || !height_store || !pair_buffer || !bounds_buffer || !height_buffer || !MultipartStorage(resources, reduced, 2u)) return false;
    const auto pair_count = pair_buffer->size_bytes / 12u, vertices = resources.at(bank.vertex)->size_bytes / 32u;
    const auto indices = resources.at(bank.index)->size_bytes / 4u, height_pixels = height_buffer->size_bytes / 4u;
    if (pair_count > vertices || bounds_buffer->size_bytes != 24u * RasterGroups(pair_count) ||
        height_pixels < 4u || (height_pixels & (height_pixels - 1u)) != 0u) return false;

    const auto height_at = static_cast<std::size_t>(height_store - blocks.data());
    auto at = height_at;
    while (at > 0u && (entry(blocks[at - 1u]) == "RasterWorkCS" || entry(blocks[at - 1u]) == "RasterFilterCS")) --at;
    if (at == height_at || upload >= blocks[at].start || blocks[at].bound.size() != 1u ||
        !MultipartStorage(resources, blocks[at].bound[0], 6u)) return false;
    const auto work_a = blocks[at].bound[0];
    std::map<std::uint32_t, std::uint32_t> images, instances;
    auto add_slot = [&](auto& slots, std::uint32_t rid) {
        const auto p = slots.emplace(resources.at(rid)->binding_slot, rid);
        return p.first->second == rid;
    };
    for (const auto& part : bank.parts) {
        if (!add_slot(images, part.material) || !add_slot(instances, part.instance)) return false;
    }
    for (const auto id : bank.masks) if (!add_slot(images, id)) return false;
    std::vector<std::uint32_t> destinations{height};
    for (const auto& [slot, id] : images) {
        if (slot != kImageSlot + destinations.size() - 1u) return false;
        destinations.push_back(id);
    }

    std::map<std::uint32_t, std::uint32_t> slot_ids;
    auto consume = [&](const RasterInitBlock& block, std::string_view role,
                       std::initializer_list<std::uint32_t> slots, std::uint64_t count, std::uint32_t threads = 64u) {
        if (block.bound.size() != slots.size() || used_blocks.count(block.start) || block.groups != RasterGroups(count, threads)) return false;
        std::vector<std::tuple<std::string_view, std::string_view, std::uint32_t>> expected;
        std::size_t parameter = 0u;
        for (const auto slot : slots) {
            const auto id = block.bound[parameter];
            const auto r = MultipartStorage(resources, id, slot);
            if (!r || slot_ids.emplace(slot, id).first->second != id) return false;
            expected.emplace_back(r->name, slot == 8u ? "srv" : "uav", slot);
            proof.bindings.insert({block.root, static_cast<std::uint32_t>(parameter++), id});
        }
        if (!RasterRoot(*roots.at(block.root), kRasterInit, expected, 2u) ||
            !RasterShader(*shaders.at(block.shader), kRasterInit, block.root, role, "cs_6_0", threads, 1u, 1u) ||
            !bank.shaders.insert(block.shader).second) return false;
        used_blocks.insert(block.start);
        bank.roots.insert(block.root);
        bank.resources.insert(block.bound.begin(), block.bound.end());
        return true;
    };

    std::uint64_t max_pixels = 0u;
    for (const auto destination : destinations) {
        const auto store = find("RasterStoreCS", [&](const auto& ids) { return ids.size() == 2u && ids[1] == destination; });
        if (!store) return false;
        const auto stop = static_cast<std::size_t>(store - blocks.data());
        if (at >= stop) return false;
        auto mip_end = stop + 1u;
        while (mip_end < blocks.size() && entry(blocks[mip_end]) == "RasterMipCS" && blocks[mip_end].bound.size() == 1u &&
               blocks[mip_end].bound[0] == destination) ++mip_end;
        const auto pixels = destination == height ? height_pixels : RasterMipPixels(resources.at(destination)->size_bytes, blocks, stop, mip_end);
        if (!pixels || (destination == height && mip_end != stop + 1u)) return false;
        std::set<std::uint32_t> initialized;
        std::uint32_t branches = 0u;
        for (; at < stop; ++at) {
            const auto& block = blocks[at];
            if (entry(block) == "RasterWorkCS") {
                if (++branches > 2u || block.bound.size() != 1u || block.bound[0] != work_a ||
                    !consume(block, "RasterWorkCS", {6u}, pixels)) return false;
            } else {
                if (entry(block) != "RasterFilterCS" || block.bound.size() != 2u || !initialized.count(block.bound[0])) return false;
                const auto src = resources.at(block.bound[0])->binding_slot;
                if (!consume(block, "RasterFilterCS", {src, 13u - src}, pixels)) return false;
            }
            initialized.insert(block.bound.back());
        }
        max_pixels = (std::max)(max_pixels, pixels * branches);
        const auto src = resources.at(store->bound[0])->binding_slot, slot = resources.at(destination)->binding_slot;
        if (!branches || (src != 6u && src != 7u) || !initialized.count(store->bound[0]) ||
            !consume(*store, "RasterStoreCS", {src, slot}, pixels)) return false;
        for (at = stop + 1u; at < mip_end; ++at) {
            // The complete mip dispatch chain was matched to the byte capacity above.
            if (!consume(blocks[at], "RasterMipCS", {slot}, blocks[at].groups * 64u)) return false;
        }
    }
    for (auto slot : {6u, 7u}) {
        const auto found = slot_ids.find(slot);
        if (found != slot_ids.end() && resources.at(found->second)->size_bytes != 8u * max_pixels) return false;
    }
    auto next = [&](const RasterInitBlock* block, std::string_view role, std::initializer_list<std::uint32_t> slots,
                    std::uint64_t count, std::uint32_t threads = 64u) {
        if (at >= blocks.size() || &blocks[at] != block) return false;
        return consume(blocks[at++], role, slots, count, threads);
    };
    if (!next(displace, "RasterDisplaceCS", {5u, 0u}, pair_count) ||
        !next(bounds, "RasterBoundsCS", {0u, 1u}, pair_count) ||
        !next(center, "RasterCenterCS", {1u, 2u}, 1u) ||
        !next(mesh, "RasterMeshCS", {0u, 2u, 3u, 4u}, (std::max)(vertices, indices))) return false;
    auto instance_slot = kInstanceSlot;
    for (const auto& [slot, id] : instances) {
        if (slot != instance_slot++) return false;
        const auto block = find("RasterInstanceCS", [&](const auto& ids) { return ids.size() == 1u && ids[0] == id; });
        if (!next(block, "RasterInstanceCS", {slot}, resources.at(id)->size_bytes / 80u)) return false;
    }
    for (const auto& part : bank.parts) {
        const auto block = find("RasterArgsCS", [&](const auto& ids) { return ids.size() == 2u && ids[0] == bank.table && ids[1] == part.arguments; });
        if (!next(block, "RasterArgsCS", {8u, resources.at(part.arguments)->binding_slot}, 5u)) return false;
    }
    return true;
}
