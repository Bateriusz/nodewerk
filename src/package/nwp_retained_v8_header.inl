// Finite retained composition directories. Validate offsets and liveness before reading
// draws or admitting the owner context used by its RGR1/RGR2 packets.
struct RetainedCompositionGeometry {
    std::uint32_t recipe = 0u, version = 0u, first = 0u, vertices = 0u;
    std::uint32_t material = 0u, source_pass = 0u, primitives = 0u, placements = 0u;
};

struct RetainedCompositionImage {
    std::uint32_t resource = 0u, work_a = 0u, work_b = 0u;
    RetainedImageShape shape{};
};

struct RetainedCompositionMaterial {
    std::uint32_t id = 0u, role = 0u, image = 0u, sampler = 0u, cull = 0u;
};

struct RetainedCompositionBatch {
    std::uint32_t geometry = 0u, material = 0u, first = 0u, count = 0u, caster = 0u;
};

struct RetainedCompositionShape {
    // RDLB extends the v10 shader ABI with an independently typed post bank.
    std::uint32_t version = 0u;
    std::uint32_t spatial_resource = 0u, spatial_stages = 0u;
    std::uint32_t table = 0u, words = 0u, draws = 0u;
    std::uint32_t geometry_count = 0u, image_count = 0u, material_count = 0u;
    std::uint32_t model_count = 0u, batch_count = 0u, instance_count = 0u;
    std::uint32_t lights = 0u, shadow_mask = 0u, caster_mask = 0u;
    std::uint32_t stored_triangles = 0u, placements = 0u, view_triangles = 0u, submitted_triangles = 0u;
    std::uint32_t draw_offset = 0u;
    std::uint32_t storage_width = 0u, storage_height = 0u;
    std::uint32_t present_width = 0u, present_height = 0u;
    std::uint32_t active_width = 0u, active_height = 0u;
    std::uint32_t shell_ordinal=0xffffffffu,dots_ordinal=0xffffffffu;
    std::uint32_t shell_resource=0u,dots_resource=0u,shell_levels=0u,shell_aliases=0u;
    std::array<RetainedCompositionGeometry, 4u> geometries{};
    std::array<RetainedCompositionImage, 4u> images{};
    std::array<RetainedCompositionMaterial, 4u> materials{};
    std::array<RetainedCompositionBatch, 12u> batches{};
    std::vector<std::uint32_t> models;
};

bool ReadRetainedCompositionHeader(const ParameterRecord& parameter, RetainedCompositionShape& shape) {
    const auto& bytes = parameter.value;
    const bool spatial = parameter.type == kRetainedDrawsTypeV11;
    const bool shell = parameter.type == kRetainedDrawsTypeV10 || spatial;
    const bool aperture = parameter.type == kRetainedDrawsTypeV9 || shell;
    shape.version = shell ? 10u : aperture ? 9u : 8u;
    shape.shell_ordinal=shape.dots_ordinal=0xffffffffu;
    shape.shell_resource=shape.dots_resource=shape.shell_levels=shape.shell_aliases=0u;
    if ((!aperture && parameter.type != kRetainedDrawsTypeV8) || !parameter.parameter_id ||
        parameter.name != "nw.buffer.init." + std::to_string(parameter.parameter_id) ||
        parameter.phase != "initialization" || parameter.timeline_start_frame || parameter.timeline_end_frame ||
        parameter.timeline_step || parameter.timeline_interpolation != "none" || bytes.size() < 128u ||
        bytes.size() > kMaxRetainedDrawBytesV8 || bytes.size() % 4u || parameter.component_count != bytes.size() / 4u) return false;
    auto word = [&](std::size_t n) { return ReadU32(bytes.data() + 4u * n); };
    if (word(0) != (spatial ? 0x424c4452u : shell ? 0x414c4452u : aperture ? 0x394c4452u : 0x384c4452u) ||
        word(1) != (spatial ? 11u : shape.version) || word(2) != bytes.size() / 4u ||
        word(3) != parameter.parameter_id) return false;
    shape.table = word(3); shape.words = word(2); shape.draws = word(4);
    shape.geometry_count = word(5); shape.image_count = word(6); shape.material_count = word(7);
    shape.model_count = word(8); shape.batch_count = word(9); shape.instance_count = word(10);
    shape.lights = word(11); shape.shadow_mask = word(12); shape.caster_mask = word(13);
    shape.stored_triangles = word(14); shape.placements = word(15);
    shape.view_triangles = word(16); shape.submitted_triangles = word(17);
    if (!shape.draws || shape.draws > kMaxRetainedDraws || !shape.geometry_count || shape.geometry_count > 4u ||
        !shape.image_count || shape.image_count > 4u || !shape.material_count || shape.material_count > 4u ||
        !shape.model_count || shape.model_count > 8u || !shape.batch_count || shape.batch_count > 12u ||
        shape.instance_count < shape.batch_count || shape.instance_count > 32u * shape.batch_count ||
        !shape.lights || shape.lights > 8u || shape.shadow_mask >= (1u << shape.lights) ||
        std::popcount(shape.shadow_mask) > 4 || shape.caster_mask >= (1u << shape.batch_count) ||
        !shape.stored_triangles || shape.stored_triangles > 16384u || !shape.placements || shape.placements > 2048u ||
        !shape.view_triangles || shape.view_triangles > 131072u || !shape.submitted_triangles || shape.submitted_triangles > 262144u) return false;
    const auto geometry = 32u;
    const auto image = geometry + 12u * shape.geometry_count;
    const auto material = image + 8u * shape.image_count;
    const auto batch = material + 16u * shape.material_count;
    const auto instance = batch + 8u * shape.batch_count;
    const auto draw = instance + shape.instance_count;
    const auto total = draw + 32u * shape.draws;
    if (word(18) != geometry || word(19) != image || word(20) != material ||
        word(21) != batch || word(22) != instance || word(23) != draw || total != shape.words) return false;
    shape.draw_offset = draw;
    shape.spatial_resource = spatial ? word(30u) : 0u;
    shape.spatial_stages = 0u;
    if (spatial && (!shape.spatial_resource || shape.spatial_resource == shape.table)) return false;
    for (auto i = spatial ? 31u : aperture ? 30u : 24u; i < 32u; ++i) if (word(i)) return false;
    if (aperture) {
        shape.storage_width = word(24); shape.storage_height = word(25);
        shape.present_width = word(26); shape.present_height = word(27);
        const auto w = shape.storage_width, h = shape.storage_height;
        const auto pw = shape.present_width, ph = shape.present_height;
        const auto a = word(28), b = word(29);
        if (w < 2u || w > 1024u || h < 2u || h > 1024u || !std::has_single_bit(w) || !std::has_single_bit(h) ||
            w * h > 524288u || pw < 2u || pw > 8192u || ph < 2u || ph > 8192u ||
            !a || a > 65535u || !b || b > 65535u || std::gcd(a, b) != 1u) return false;
        const auto fitted_width = (std::min)(pw, ph * a / b), fitted_height = (std::min)(ph, pw * b / a);
        if (!fitted_width || !fitted_height) return false;
        shape.active_width = (std::min)(fitted_width, w);
        shape.active_height = (std::min)(fitted_height, h);
    }
    std::uint64_t triangles = 0u, primitives = 0u, image_bytes = 0u;
    for (auto i = 0u; i < shape.geometry_count; ++i) {
        const auto at = geometry + 12u * i;
        auto& g = shape.geometries[i];
        g.recipe = word(at + 1u); g.version = word(at + 2u); g.first = word(at + 3u); g.vertices = word(at + 4u);
        g.material = word(at + 7u); g.source_pass = word(at + 8u);
        g.primitives = word(at + 9u); g.placements = word(at + 10u);
        if (word(at) != i || !g.recipe || (g.version != 1u && g.version != 2u && !(shell && g.version==3u)) ||
            g.first != 3u * triangles || word(at + 5u) != g.first || word(at + 6u) != g.vertices ||
            !g.vertices || g.vertices % 3u || g.material > 65535u || g.source_pass > 65535u ||
            !g.primitives || g.primitives > 64u || !g.placements || g.placements > 2048u || word(at + 11u)) return false;
        if(g.version==3u) {
            if(shape.shell_ordinal!=0xffffffffu || g.source_pass || g.primitives!=1u || g.placements!=1u ||
               (g.vertices!=144u && g.vertices!=576u && g.vertices!=2304u))return false;
            shape.shell_ordinal=i;
        }
        triangles += g.vertices / 3u; primitives += g.primitives;
        if (triangles > 16384u || primitives > 64u) return false;
    }
    if (triangles != shape.stored_triangles) return false;
    for (auto i = 0u; i < shape.image_count; ++i) {
        const auto at = image + 8u * i;
        auto& im = shape.images[i];
        im.resource = word(at + 1u); im.work_a = word(at + 2u); im.work_b = word(at + 3u);
        im.shape.width = word(at + 4u); im.shape.height = word(at + 5u); im.shape.branches = word(at + 6u);
        const auto extent = im.shape.width;
        if (word(at) != i || !im.resource || !im.work_a || !im.work_b || extent < 2u || extent > 1024u ||
            extent != im.shape.height || (extent & (extent - 1u)) ||
            (im.shape.branches != 1u && !(shell && im.shape.branches==2u)) ||
            word(at + 7u) != static_cast<std::uint32_t>(std::bit_width(extent))) return false;
        if(shell && im.shape.branches==2u) {
            if(shape.dots_ordinal!=0xffffffffu)return false;
            shape.dots_ordinal=i;
        }
        im.shape.packed_texels = 0u;
        for (auto side = extent; side; side /= 2u) im.shape.packed_texels += side * side;
        image_bytes += 16ull * extent * extent + 4ull * im.shape.packed_texels;
    }
    if (image_bytes > kMaxBufferBytes) return false;
    std::set<std::uint32_t> material_ids;
    for (auto i = 0u; i < shape.material_count; ++i) {
        const auto at = material + 16u * i;
        auto& m = shape.materials[i];
        m.id = word(at); m.role = word(at + 1u); m.image = word(at + 2u); m.sampler = word(at + 3u); m.cull = word(at + 4u);
        if (m.id > 65535u || !material_ids.insert(m.id).second || m.role > 1u || m.image >= shape.image_count ||
            (m.role == 0u ? (m.sampler > 1u || m.cull) : (m.sampler != 2u || m.cull > 1u))) return false;
        for (auto j = 5u; j < 11u; ++j) if (!RetainedRecipeFloat(word(at + j), 0.0f, 1.0f)) return false;
        for (auto j = 11u; j < 16u; ++j) if (word(at + j)) return false;
    }
    std::uint32_t used_geometry = 0u, used_images = 0u, used_materials = 0u, used_models = 0u;
    std::uint32_t first = 0u, caster_mask = 0u, lit_batches = 0u, caster_batches = 0u;
    std::uint64_t placements = 0u, view = 0u, lit = 0u, caster = 0u;
    for (auto i = 0u; i < shape.batch_count; ++i) {
        const auto at = batch + 8u * i;
        auto& b = shape.batches[i];
        b.geometry = word(at + 1u); b.material = word(at + 2u); b.first = word(at + 3u);
        b.count = word(at + 4u); b.caster = word(at + 5u);
        if (word(at) != i || b.geometry >= shape.geometry_count || b.material >= shape.material_count ||
            b.first != first || !b.count || b.count > 32u || b.caster > 1u || word(at + 6u) || word(at + 7u)) return false;
        const auto& g = shape.geometries[b.geometry]; const auto& m = shape.materials[b.material];
        if (g.material != m.id || (m.role && b.caster)) return false;
        first += b.count;
        used_geometry |= 1u << b.geometry; used_materials |= 1u << b.material; used_images |= 1u << m.image;
        const auto work = std::uint64_t(g.vertices / 3u) * b.count;
        placements += std::uint64_t(g.placements) * b.count; view += work;
        if (!m.role) { lit += work; ++lit_batches; }
        if (b.caster) { caster_mask |= 1u << i; caster += work; ++caster_batches; }
    }
    if (first != shape.instance_count || !lit_batches || used_geometry != (1u << shape.geometry_count) - 1u ||
        used_materials != (1u << shape.material_count) - 1u || used_images != (1u << shape.image_count) - 1u ||
        caster_mask != shape.caster_mask) return false;
    shape.models.clear(); shape.models.reserve(shape.instance_count);
    for (auto i = 0u; i < shape.instance_count; ++i) {
        const auto model = word(instance + i);
        if (model >= shape.model_count) return false;
        used_models |= 1u << model; shape.models.push_back(model);
    }
    if(shell) {
        if(shape.shell_ordinal==0xffffffffu || shape.dots_ordinal==0xffffffffu)return false;
        std::uint32_t shell_batches=0u,shell_material=0xffffffffu;
        for(auto i=0u;i<shape.batch_count;++i) {
            const auto& b=shape.batches[i];
            if(b.geometry!=shape.shell_ordinal)continue;
            if(++shell_batches!=1u || b.caster || b.count!=1u || shape.models[b.first]!=0u)return false;
            const auto& m=shape.materials[b.material];shell_material=b.material;
            if(m.role!=1u || m.image!=shape.dots_ordinal || m.sampler!=2u || m.cull)return false;
        }
        if(shell_batches!=1u)return false;
        std::uint32_t material_users=0u,image_users=0u;
        for(auto i=0u;i<shape.batch_count;++i)material_users+=shape.batches[i].material==shell_material;
        for(auto i=0u;i<shape.material_count;++i)image_users+=shape.materials[i].image==shape.dots_ordinal;
        if(material_users!=1u || image_users!=1u)return false;
    }
    const auto shadows = static_cast<std::uint32_t>(std::popcount(shape.shadow_mask));
    return used_models == (1u << shape.model_count) - 1u && placements == shape.placements && view == shape.view_triangles &&
        6u * shadows * caster + 2u * view + shape.lights * lit == shape.submitted_triangles &&
        6u * shadows * caster_batches + 2u * shape.batch_count + shape.lights * lit_batches == shape.draws;
}

bool ReadRetainedCompositionRows(const ParameterRecord& parameter, std::uint32_t& table,
                                 std::vector<RetainedRow>& rows) {
    RetainedCompositionShape shape;
    if (!ReadRetainedCompositionHeader(parameter, shape)) return false;
    table = shape.table;
    for (auto i = 0u; i < shape.draws; ++i) {
        const auto row = parameter.value.data() + 4u * shape.draw_offset + 128u * i;
        std::array<std::uint32_t, 31u> w;
        for (auto j = 0u; j < w.size(); ++j) w[j] = ReadU32(row + 4u * j);
        if (ReadU32(row + 124u)) return false;
        rows.push_back({w[0], w[1], w[2], w[3], w[4], w[5], w[6], w[7], w[8], w[9], w[10], w[11],
                        w[12], w[13], w[14], w[15], w[16], w[17], w[18], w[19], w[20], w[21], w[22], w[23],
                        w[24], w[25], w[26], w[27], w[28], w[29], w[30]});
    }
    return true;
}

bool ReadRetainedShellImageBindings(const Package& package,
                                    std::map<std::uint32_t,RetainedCompositionShape>& owners) {
    for(const auto& parameter:package.parameters) {
        if (parameter.type != kRetainedDrawsTypeV10 && parameter.type != kRetainedDrawsTypeV11) continue;
        RetainedCompositionShape shape;
        if(!ReadRetainedCompositionHeader(parameter,shape) || !owners.emplace(shape.table,shape).second)return false;
    }
    std::set<std::uint32_t> newest;
    for(const auto& parameter:package.parameters)
        if(parameter.type==kRetainedDrawsTypeV12)newest.insert(parameter.parameter_id);
    std::set<std::uint32_t> resources;
    for(const auto& parameter:package.parameters) {
        if (!IsRetainedShellImageType(parameter.type) && parameter.type != kRetainedSpatialType) continue;
        const bool spatial = parameter.type == kRetainedSpatialType;
        if(parameter.value.size()<64u)return false;
        const auto owner = ReadU32(parameter.value.data()+(spatial?16u:8u));
        if(newest.count(owner))continue;
        if(!parameter.parameter_id ||
           parameter.name!="nw.buffer.init."+std::to_string(parameter.parameter_id) ||
           parameter.phase!="initialization" || parameter.timeline_start_frame || parameter.timeline_end_frame ||
           parameter.timeline_step || parameter.timeline_interpolation!="none" ||
           parameter.component_count*4ull!=parameter.value.size() ||
           std::count_if(package.parameters.begin(),package.parameters.end(),
               [&](const auto& p){return p.name==parameter.name;})!=1 || !resources.insert(parameter.parameter_id).second)return false;
        const auto found=owners.find(owner);
        if(found==owners.end())return false;
        auto& shape=found->second;
        const auto resource=std::find_if(package.resources.begin(),package.resources.end(),
            [&](const auto& r){return r.resource_id==parameter.parameter_id;});
        if (resource == package.resources.end() || resource->size_bytes != parameter.value.size()) return false;
        if (spatial) {
            spatialwire::Shape packet;
            if (shape.spatial_stages || !shape.spatial_resource || shape.spatial_resource != parameter.parameter_id ||
                !IsRetainedSpatialResource(*resource) || !spatialwire::Decode(parameter.value, packet) ||
                packet.resource != parameter.parameter_id || packet.owner != owner || packet.width != shape.storage_width ||
                packet.height != shape.storage_height || packet.active_width != shape.active_width ||
                packet.active_height != shape.active_height) return false;
            shape.spatial_stages = packet.stages;
            continue;
        }
        if (RetainedShellImagePayloadType(*resource) != parameter.type) return false;
        if(parameter.type==kRetainedShellRecipeType) {
            shellwire::Shape packet;
            if(!shellwire::Decode(parameter.value,packet) || packet.owner!=owner ||
               packet.ordinal!=shape.shell_ordinal || shape.shell_resource)return false;
            const auto& g=shape.geometries[packet.ordinal];
            if(parameter.parameter_id!=g.recipe || packet.material!=g.material || packet.triangles*3u!=g.vertices)return false;
            shape.shell_resource=parameter.parameter_id;shape.shell_levels=packet.levels;shape.shell_aliases=packet.aliases;
        } else {
            dotswire::Shape packet;
            if(!dotswire::Decode(parameter.value,packet) || packet.owner!=owner ||
               packet.ordinal!=shape.dots_ordinal || shape.dots_resource)return false;
            const auto& im=shape.images[packet.ordinal];
            if(packet.width!=im.shape.width || packet.height!=im.shape.height)return false;
            shape.dots_resource=parameter.parameter_id;
        }
    }
    return std::all_of(owners.begin(),owners.end(),[](const auto& item){
        const auto& shape = item.second;
        return shape.shell_resource && shape.dots_resource && bool(shape.spatial_resource) == bool(shape.spatial_stages);
    });
}
