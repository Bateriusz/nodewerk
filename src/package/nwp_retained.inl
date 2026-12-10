// Inner wire ownership parser for retained rendering. Included after the
// common raster instruction/root helpers in nwp_format.cpp.
constexpr std::uint32_t kRetainedMagic = 0x314c4452u;
constexpr std::uint32_t kNoRetainedValue = 0xffffffffu;

struct RetainedRow {
    std::uint32_t id, phase, role, order, image;
    std::uint32_t arguments, vertex, index, first_index, index_count, first_vertex, vertex_count;
    std::uint32_t pose, first_instance, instance_count, vs, ps, root;
    std::uint32_t color, depth, state, material, retained, light, face, clock, table;
};

bool ReadRetainedRows(const ParameterRecord& parameter, std::uint32_t& table,
                      std::vector<RetainedRow>& rows) {
    const auto& value = parameter.value;
    if (value.size() < 16u || ReadU32(value.data()) != kRetainedMagic || ReadU32(value.data() + 4u) != 1u) return false;
    const auto count = ReadU32(value.data() + 8u);
    table = ReadU32(value.data() + 12u);
    if (!table || count < 17u || count > kMaxRetainedDraws || value.size() != 16u + 128u * count ||
        parameter.name != "nw.buffer.init." + std::to_string(table) || parameter.phase != "initialization" ||
        parameter.component_count != value.size() / 4u || parameter.timeline_start_frame || parameter.timeline_end_frame ||
        parameter.timeline_step || parameter.timeline_interpolation != "none") return false;
    for (std::uint32_t i = 0u; i < count; ++i) {
        std::array<std::uint32_t, 27u> w;
        const auto row = value.data() + 16u + i * 128u;
        for (std::size_t j = 0u; j < w.size(); ++j) w[j] = ReadU32(row + j * 4u);
        for (auto j = w.size(); j < 32u; ++j) if (ReadU32(row + j * 4u)) return false;
        rows.push_back({w[0], w[1], w[2], w[3], w[4], w[5], w[6], w[7], w[8], w[9], w[10], w[11],
                        w[12], w[13], w[14], w[15], w[16], w[17], w[18], w[19], w[20], w[21], w[22], w[23],
                        w[24], w[25], w[26]});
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
};

struct RetainedProgram {
    const RetainedResources& resources;
    const RetainedRoots& roots;
    const RetainedShaders& shaders;
    RasterOwnership proof;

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
                  std::uint32_t x, std::uint32_t y, std::uint32_t tx, std::uint32_t ty) {
        using T = RasterType;
        const auto op = Take(std::string(phase) + ".dispatch", {T::U32, T::U32, T::U32, T::ShaderRef});
        if (!op) return false;
        const auto& a = op->operands;
        const auto sid = a[3].u32;
        if (a[0].u32 != x || a[1].u32 != y || a[2].u32 != 1u || !program.shaders.count(sid) ||
            !RasterShader(*program.shaders.at(sid), family, root, entry, "cs_6_0", tx, ty, 1u)) return false;
        return program.proof.shaders.insert(sid).second;
    }

    bool InitCompute(std::string_view entry, std::uint32_t& root, std::initializer_list<RetainedView> views,
                     std::uint32_t count, std::uint32_t threads = 64u) {
        return Root("init", kRetainedInit, false, root, views) &&
            Dispatch("init", kRetainedInit, entry, root, (count + threads - 1u) / threads, 1u, threads, 1u);
    }

    bool Targets(std::string_view phase, const RetainedRow& r, bool camera = false) {
        using T = RasterType;
        if (!Exact(std::string(phase) + ".set_render_targets", {{T::ResourceRef, r.color}, {T::ResourceRef, r.depth}})) return false;
        const auto viewport = Take(std::string(phase) + ".set_viewport_scissor", {T::U32, T::U32, T::U32, T::U32});
        if (!viewport) return false;
        const auto& v = viewport->operands;
        if (!camera) {
            if (v[0].u32 || v[1].u32 || v[2].u32 != 512u || v[3].u32 != 512u) return false;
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
        constexpr std::string_view pixel[]{"RetainedProducerPS", "RetainedShadowPS", "RetainedAmbientPS", "RetainedLightPS", "RetainedPostPS"};
        const auto vertex = row.role == 0u ? "RetainedProducerVS" : row.role == 1u ? "RetainedShadowVS" : "RetainedCameraVS";
        return row.role < std::size(pixel) && program.shaders.count(row.vs) && program.shaders.count(row.ps) &&
            RasterShader(*program.shaders.at(row.vs), kRetainedSurface, row.root, vertex, "vs_6_0", 1u, 1u, 1u) &&
            RasterShader(*program.shaders.at(row.ps), kRetainedSurface, row.root, pixel[row.role], "ps_6_0", 1u, 1u, 1u) &&
            program.proof.shaders.insert(row.vs).second && program.proof.shaders.insert(row.ps).second &&
            Exact(std::string(phase) + ".set_graphics_pipeline", {{T::ShaderRef, row.vs}}) &&
            Exact(std::string(phase) + ".execute_indirect", {{T::ResourceRef, row.arguments}, {T::U32, 1u}});
    }

    bool Barrier(std::uint32_t state, std::uint32_t resource) {
        return Exact("frame.barrier", {{RasterType::U32, state}, {RasterType::ResourceRef, resource}});
    }
};

bool RetainedMeshRows(RetainedProgram& p, std::uint32_t table, const std::vector<RetainedRow>& rows,
                      std::vector<RetainedProducer>& producers, std::uint32_t& fragments) {
    if (!p.Storage(table, kRetainedInit, 0u, 16u + 128u * rows.size())) return false;
    for (std::size_t i = 0u; i < rows.size(); ++i) {
        const auto& r = rows[i];
        if (r.id != i || r.table != table || r.first_instance || r.instance_count != 1u ||
            !p.roots.count(r.root) || !p.shaders.count(r.vs) || !p.shaders.count(r.ps) ||
            !p.Storage(r.arguments, kRetainedInit, 10u, 20u)) return false;
    }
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

bool RetainedInitProgram(const Package& package, RetainedProgram& p, std::uint32_t table,
                         const std::vector<RetainedRow>& rows, std::vector<RetainedProducer>& producers,
                         std::uint32_t fragments, std::size_t upload, std::size_t& first, std::uint32_t& attenuation,
                         std::uint32_t& attributes) {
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
        !p.Storage(attenuation, kRetainedInit, 1u, 32u * 32u * 32u * 4u)) return false;
    for (auto& producer : producers) {
        std::uint32_t geometry_root = 0u, pack_root = 0u, mip_root = 0u;
        if (!cursor.InitCompute("RetainedProducerCS", geometry_root,
                {{"vertices", "uav", 0u, producer.vertex}, {"indices", "uav", 1u, producer.index}}, producer.vertices) ||
            !cursor.Targets("init", rows[producer.start]) ||
            !cursor.Root("init", kRetainedSurface, true, producer.root, {{"attenuation", "srv", 0u, attenuation}})) return false;
        for (auto i = producer.start; i < producer.end; ++i) if (!cursor.Draw("init", rows[i])) return false;
        if (!cursor.InitCompute("RetainedPackCS", pack_root, {{"color", "srv", 0u, producer.color},
                {"image_work", "uav", 0u, producer.work}, {"image", "uav", 1u, producer.image}}, 512u * 512u) ||
            !p.Storage(producer.image, kRetainedInit, 8u, 4u * 349525u) || !p.Storage(producer.work, kRetainedInit, 9u, 8u * 349525u)) return false;
        for (std::uint32_t side = 256u; side; side /= 2u)
            if (!cursor.InitCompute("RetainedMipCS", mip_root,
                {{"image_work", "uav", 0u, producer.work}, {"image", "uav", 1u, producer.image}}, side * side)) return false;
    }
    auto vertex = rows.back().vertex, index = rows.back().index;
    if (!cursor.InitCompute("RetainedReceiverCS", receiver_root,
        {{"vertices", "uav", 0u, vertex}, {"indices", "uav", 1u, index}, {"attributes", "uav", 2u, attributes}}, 36u * fragments) ||
        !p.Storage(attributes, kRetainedInit, 4u, 32u * fragments)) return false;
    for (auto i = first; i < cursor.pos; ++i) p.proof.initialization.insert(i);
    p.proof.initialization.insert(upload);
    return true;
}

bool RetainedFrameProgram(const std::vector<Instruction>& frame, RetainedProgram& p,
                          const std::vector<RetainedRow>& rows, const std::vector<RetainedProducer>& producers,
                          std::uint32_t fragments, std::uint32_t attenuation, std::uint32_t attributes,
                          std::size_t begin, std::size_t end) {
    using T = RasterType;
    const auto start = rows.size() - 16u;
    auto clock = 1u, output = 2u, poses = rows.back().pose;
    std::uint32_t pose_root = 0u, output_root = 0u, observed = 0u;
    RetainedCursor cursor{frame, begin, end, p};
    if (rows.back().retained != producers.front().image ||
        !cursor.Exact("frame.set_timeline", {{T::U32, 1u}, {T::U64, 0u}}) ||
        !cursor.Root("frame", kRetainedOutput, false, pose_root, {{"time", "cbv", 0u, clock},
            {"attributes", "srv", 0u, attributes}, {"poses", "uav", 0u, poses}}) ||
        !cursor.Dispatch("frame", kRetainedOutput, "RetainedPoseCS", pose_root, (fragments + 63u) / 64u, 1u, 64u, 1u) ||
        !cursor.Barrier(4u, poses) || !cursor.Barrier(7u, poses)) return false;
    for (auto i = start; i < start + 12u; ++i) {
        const auto& row = rows[i];
        auto root = row.root;
        if (!cursor.Targets("frame", row) ||
            !cursor.Root("frame", kRetainedSurface, true, root, {{"time", "cbv", 0u, clock}, {"poses", "srv", 0u, poses}}) ||
            !cursor.Draw("frame", row)) return false;
    }
    for (auto i = start; i < start + 12u; ++i) if (!cursor.Barrier(8u, rows[i].depth)) return false;
    const auto& ambient = rows[start + 12u];
    auto ambient_root = ambient.root;
    if (!cursor.Targets("frame", ambient, true) || !cursor.Root("frame", kRetainedSurface, true, ambient_root,
            {{"time", "cbv", 0u, clock}, {"poses", "srv", 0u, poses}}) || !cursor.Draw("frame", ambient)) return false;
    for (std::size_t i = 0u; i < 2u; ++i) {
        std::array<std::uint32_t, 6u> faces;
        for (std::size_t f = 0u; f < faces.size(); ++f) faces[f] = rows[start + i * 6u + f].depth;
        const auto& row = rows[start + 13u + i];
        auto root = row.root;
        if (!cursor.Root("frame", kRetainedSurface, true, root, {{"time", "cbv", 0u, clock}, {"poses", "srv", 0u, poses},
            {"attenuation", "srv", 1u, attenuation}, {"shadow0", "srv", 2u, faces[0]}, {"shadow1", "srv", 3u, faces[1]},
            {"shadow2", "srv", 4u, faces[2]}, {"shadow3", "srv", 5u, faces[3]}, {"shadow4", "srv", 6u, faces[4]}, {"shadow5", "srv", 7u, faces[5]}}) ||
            !cursor.Draw("frame", row)) return false;
    }
    const auto& post = rows.back();
    auto post_root = post.root, image = post.retained, color = post.color;
    const auto c = p.resources.at(color);
    if (!cursor.Barrier(8u, image) || !cursor.Root("frame", kRetainedSurface, true, post_root,
        {{"time", "cbv", 0u, clock}, {"poses", "srv", 0u, poses}, {"image", "srv", 1u, image}}) ||
        !cursor.Draw("frame", post) ||
        !cursor.Root("frame", kRetainedOutput, false, output_root, {{"time", "cbv", 0u, clock},
            {"color", "srv", 0u, color}, {"image", "srv", 1u, observed}, {"output", "uav", 0u, output}}) ||
        !std::any_of(producers.begin(), producers.end(), [&](const auto& producer) { return producer.image == observed; }) ||
        !cursor.Barrier(4u, output) || !cursor.Dispatch("frame", kRetainedOutput, "RetainedOutputCS", output_root,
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

bool ParseRetainedOwnership(const Package& package, RasterOwnership& proof) {
    using T = RasterType;
    if (!HasRetainedRecords(package) || !AdvertisesRaster(package.capability)) return false;
    for (auto op : kRetainedInitGraphics) {
        const auto& cap = package.capability.required_init_instructions;
        if (std::find(cap.begin(), cap.end(), op) == cap.end()) return false;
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
    std::map<std::uint32_t, std::vector<RetainedRow>> tables;
    for (const auto& parameter : package.parameters) {
        if (parameter.type != kRetainedDrawsType) continue;
        std::uint32_t table = 0u;
        std::vector<RetainedRow> rows;
        if (!ReadRetainedRows(parameter, table, rows) || std::count_if(package.parameters.begin(), package.parameters.end(),
            [&](const auto& p) { return p.name == parameter.name; }) != 1 || !tables.emplace(table, std::move(rows)).second) return false;
    }
    if (tables.empty()) return false;
    std::map<std::uint32_t, std::size_t> uploads;
    const auto& init = package.initialization;
    const auto& frame = package.frame;
    for (std::size_t i = 0u; i < init.size(); ++i) {
        const auto& op = init[i];
        if (op.opcode == "init.upload_resource" && !op.operands.empty() && tables.count(op.operands[0].u32)) {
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
    for (const auto& [table, rows] : tables) {
        if (!uploads.count(table) || !cr.resources.count(table) || cr.resources.at(table) >= uploads.at(table)) return false;
        RetainedProgram p{resources, roots, shaders, {}};
        std::vector<RetainedProducer> producers;
        std::uint32_t fragments = 0u, attenuation = 0u, attributes = 0u;
        std::size_t first = 0u;
        if (!RetainedMeshRows(p, table, rows, producers, fragments) ||
            !RetainedInitProgram(package, p, table, rows, producers, fragments, uploads.at(table), first, attenuation, attributes)) return false;
        const auto first_args = rows[rows.size() - 16u].arguments;
        std::vector<std::pair<std::size_t, std::size_t>> bodies;
        for (const auto& [a, b] : candidates) {
            if (std::any_of(frame.begin() + a, frame.begin() + b, [&](const auto& op) {
                return RasterExact(op, "frame.execute_indirect", {{T::ResourceRef, first_args}, {T::U32, 1u}});
            })) bodies.emplace_back(a, b);
        }
        if (bodies.empty()) return false;
        const auto [begin, end] = bodies.front();
        if (!RetainedFrameProgram(frame, p, rows, producers, fragments, attenuation, attributes, begin, end) ||
            p.proof.resources.size() != 21u + rows.size() + 6u * producers.size() ||
            p.proof.roots.size() != 10u + 4u * producers.size() || !RetainedCheckCreations(init, p, cr, rows, first)) return false;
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
