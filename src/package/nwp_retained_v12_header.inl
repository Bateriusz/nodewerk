// RDLC uses typed palette pairs and independently retained geometry/image/pose recipes.
struct RetainedV12Material {
    std::uint32_t id, role, image, sampler, cull;
    bool specular;
};

struct RetainedV12Image {
    std::uint32_t id, width, height, kind, levels, recipe = 0u;
    std::vector<std::pair<std::string_view, std::uint32_t>> stages;
};

struct RetainedV12Shape {
    RetainedCompositionShape window;
    std::uint32_t pose_recipe = 0u, static_rows = 1u;
    std::uint32_t image_a = 0u, image_b = 0u;
    std::vector<RetainedCompositionGeometry> geometry;
    std::array<std::uint32_t,8u> geometry_tables{};
    std::vector<RetainedV12Image> images;
    std::vector<RetainedV12Material> materials;
    std::vector<RetainedCompositionBatch> batches;
    std::vector<std::pair<std::uint32_t, std::uint32_t>> palette;
};

bool RetainedV12Parameter(const ParameterRecord& p) {
    return p.parameter_id && p.name == "nw.buffer.init." + std::to_string(p.parameter_id) &&
        p.phase == "initialization" && !p.timeline_start_frame && !p.timeline_end_frame &&
        !p.timeline_step && p.timeline_interpolation == "none" && p.value.size() % 4u == 0u &&
        p.component_count == p.value.size() / 4u;
}

bool ReadRetainedV12Header(const ParameterRecord& parameter, RetainedV12Shape& shape) {
    const auto& bytes = parameter.value;
    if (parameter.type != kRetainedDrawsTypeV12 || !RetainedV12Parameter(parameter) ||
        bytes.size() < 128u || bytes.size() > kMaxRetainedDrawBytesV12) return false;
    auto word = [&](std::size_t n) { return ReadU32(bytes.data() + 4u * n); };
    auto& h = shape.window;
    const auto props = [](std::uint32_t v, auto low, auto high) {
        return v >= static_cast<std::uint32_t>(low) && v <= static_cast<std::uint32_t>(high);
    };
    if (word(0) != 0x434c4452u || word(1) != 12u || word(2) != bytes.size() / 4u ||
        word(3) != parameter.parameter_id) return false;
    h.version = 12u;h.table = word(3);h.words = word(2);h.draws = word(4);
    h.geometry_count = word(5);h.image_count = word(6);h.material_count = word(7);
    h.model_count = word(8);h.batch_count = word(9);h.instance_count = word(10);
    h.lights = word(11);h.shadow_mask = word(12);h.caster_mask = word(13);
    h.stored_triangles = word(14);h.placements = word(15);h.view_triangles = word(16);
    h.submitted_triangles = word(17);h.spatial_resource = word(30);shape.pose_recipe = word(31);
    if (!props(h.draws, 1, 80) || !props(h.geometry_count, 1, 8) || !props(h.image_count, 1, 8) ||
        !props(h.material_count, 1, 8) || !props(h.batch_count, 1, 12) || !props(h.model_count, 1, 32) ||
        !props(h.instance_count, h.batch_count, 32u * h.batch_count) || !props(h.lights, 1, 8) ||
        !h.shadow_mask || h.shadow_mask >= (1u << h.lights) || std::popcount(h.shadow_mask) > 4 ||
        !h.caster_mask || h.caster_mask >= (1u << h.batch_count) ||
        !props(h.stored_triangles, 1, 16384) || !props(h.placements, 1, 2048) ||
        !props(h.view_triangles, 1, 131072) || !props(h.submitted_triangles, 1, 262144) ||
        !h.spatial_resource || !shape.pose_recipe || h.spatial_resource == shape.pose_recipe ||
        h.table == h.spatial_resource || h.table == shape.pose_recipe) return false;
    const auto g_at = 32u, i_at = g_at + 12u * h.geometry_count, m_at = i_at + 8u * h.image_count;
    const auto b_at = m_at + 16u * h.material_count, p_at = b_at + 8u * h.batch_count;
    h.draw_offset = p_at + 2u * h.instance_count;
    if (word(18) != g_at || word(19) != i_at || word(20) != m_at || word(21) != b_at ||
        word(22) != p_at || word(23) != h.draw_offset || h.draw_offset + 32u * h.draws != h.words) return false;
    h.storage_width = word(24);h.storage_height = word(25);
    h.present_width = word(26);h.present_height = word(27);
    const auto a = word(28), b = word(29);
    const auto power = [&](auto n) { return props(n, 2, 1024) && std::has_single_bit(n); };
    if (!power(h.storage_width) || !power(h.storage_height) || h.storage_width * h.storage_height > 524288u ||
        !props(h.present_width, 2, 8192) || !props(h.present_height, 2, 8192) ||
        !props(a, 1, 65535) || !props(b, 1, 65535) || std::gcd(a, b) != 1u) return false;
    h.active_width = (std::min)({h.present_width, h.present_height * a / b, h.storage_width});
    h.active_height = (std::min)({h.present_height, h.present_width * b / a, h.storage_height});
    if (!h.active_width || !h.active_height) return false;

    std::set<std::uint32_t> resource_ids{h.table, h.spatial_resource, shape.pose_recipe};
    std::uint64_t total_vertices = 0u, total_prototypes = 0u;
    std::uint32_t skies = 0u;
    bool typed_geometry=false,literal_geometry=false;
    for (auto i = 0u; i < h.geometry_count; ++i) {
        const auto at = g_at + 12u * i;
        RetainedCompositionGeometry g{word(at+1u),word(at+2u),word(at+3u),word(at+4u),
            word(at+7u),word(at+8u),word(at+9u),word(at+10u)};
        if (word(at) != i || !g.recipe || !resource_ids.insert(g.recipe).second || !props(g.version, 3, 6) ||
            g.first != total_vertices || word(at+5u) != g.first || word(at+6u) != g.vertices ||
            !props(g.vertices, 3u, 3u*16384u) || g.vertices % 3u || g.material > 65535u || g.source_pass > 65535u ||
            !props(g.primitives, 1, 64) || !props(g.placements, 1, 2048)) return false;
        const auto bank=word(at+11u);
        if(g.version==6u) {
            if(!bank||!resource_ids.insert(bank).second)return false;
            shape.geometry_tables[i]=bank;
            typed_geometry=true;
        }else if(bank)return false;
        literal_geometry=literal_geometry||g.version==4u;
        if (g.version != 4u && g.version != 6u && (g.source_pass || g.primitives != 1u || g.placements != 1u ||
            (g.vertices != 144u && g.vertices != 576u && g.vertices != 2304u))) return false;
        if (g.version == 3u) ++skies;
        total_vertices += g.vertices;total_prototypes += g.primitives;
        shape.geometry.push_back(g);
    }
    if (total_vertices != 3u * h.stored_triangles || total_prototypes > 64u || skies != 1u || (typed_geometry&&literal_geometry)) return false;
    shape.image_a = word(i_at+2u);shape.image_b = word(i_at+3u);
    if (!shape.image_a || !shape.image_b || !resource_ids.insert(shape.image_a).second ||
        !resource_ids.insert(shape.image_b).second) return false;
    std::uint32_t dots = 0u;
    std::uint64_t image_bytes = 16ull * 1024u * 1024u;
    for (auto i = 0u; i < h.image_count; ++i) {
        const auto at = i_at + 8u * i;
        RetainedV12Image im{word(at+1u),word(at+4u),word(at+5u),word(at+6u),word(at+7u)};
        if (word(at) != i || !im.id || !resource_ids.insert(im.id).second ||
            word(at+2u) != shape.image_a || word(at+3u) != shape.image_b || !power(im.width) || im.width != im.height ||
            !props(im.kind, 1, 2) || im.levels != static_cast<std::uint32_t>(std::bit_width(im.width))) return false;
        for (auto n = im.width; n; n >>= 1u) image_bytes += 4ull*n*n;
        if (im.kind == 2u) ++dots;
        shape.images.push_back(std::move(im));
    }
    if (image_bytes > 64ull * 1024u * 1024u || dots != 1u) return false;
    std::set<std::uint32_t> material_ids;
    std::uint32_t used_images = 0u;
    for (auto i = 0u; i < h.material_count; ++i) {
        const auto at = m_at + 16u * i;
        RetainedV12Material m{word(at),word(at+1u),word(at+2u),word(at+3u),word(at+4u),word(at+11u) != 0u};
        if (m.id > 65535u || !material_ids.insert(m.id).second || m.role > 3u || m.sampler > 2u || m.cull > 1u ||
            word(at+13u) || word(at+14u) || word(at+15u)) return false;
        if (m.role == 2u) {
            if (m.image != 0xffffffffu || m.sampler || m.cull) return false;
        } else {
            if (m.image >= h.image_count || (m.role == 0u && (m.sampler == 2u || m.cull)) ||
                (m.role == 1u && m.sampler != 2u) || (m.role == 3u && (m.sampler != 1u || m.cull))) return false;
            used_images |= 1u << m.image;
        }
        for (auto j = 5u; j < 11u; ++j) {
            const auto code = word(at+j);
            const auto magnitude = code & 0x7fffffffu;
            if (magnitude && ((code & 0x80000000u) || magnitude < 0x00800000u || magnitude > 0x3f800000u))
                return false;
        }
        if (m.specular) {
            if (m.role || !props(word(at+11u), 0x41000000u, 0x42700000u) ||
                !props(word(at+12u), 0x37800000u, 0x3f800000u)) return false;
        } else if (word(at+12u)) return false;
        shape.materials.push_back(m);
    }
    if (used_images + 1u != (1u << h.image_count)) return false;
    std::uint32_t used_geometry = 0u, used_materials = 0u, poses = 0u, casters = 0u;
    std::uint64_t placements = 0u, view = 0u, submitted = 0u;
    std::uint32_t next = 0u, draws = 0u, static_owner = 0xffffffffu;
    for (auto i = 0u; i < h.batch_count; ++i) {
        const auto at = b_at + 8u * i;
        RetainedCompositionBatch row{word(at+1u),word(at+2u),word(at+3u),word(at+4u),word(at+5u)};
        if (word(at) != i || row.geometry >= h.geometry_count || row.material >= h.material_count || row.first != next ||
            !props(row.count, 1, 32) || row.count > h.instance_count - next || row.caster > 1u ||
            word(at+6u) || word(at+7u)) return false;
        const auto& geo = shape.geometry[row.geometry];const auto& mat = shape.materials[row.material];
        if (geo.material != mat.id || (row.caster && mat.role)) return false;
        bool factored = false;
        for (auto j = 0u; j < row.count; ++j) {
            const auto kind = word(p_at+2u*(next+j)), index = word(p_at+2u*(next+j)+1u);
            if (kind > 2u || (!kind && index) || (kind == 1u && (!index || index >= h.model_count)) ||
                (kind == 2u && index != j)) return false;
            if (kind == 1u) poses |= 1u << index;
            if (kind == 2u) factored = true;
            if (geo.version == 3u && (kind || row.count != 1u || mat.role != 1u)) return false;
            shape.palette.emplace_back(kind,index);
        }
        if (factored) {
            if (mat.role != 3u || row.count != geo.placements || (static_owner != 0xffffffffu && static_owner != row.geometry) ||
                !std::all_of(shape.palette.end()-row.count,shape.palette.end(),[](auto pair) { return pair.first == 2u; })) return false;
            static_owner = row.geometry;shape.static_rows = row.count;
        }
        const auto triangles = std::uint64_t{geo.vertices/3u} * row.count;
        std::uint32_t passes = mat.role == 0u ? 2u + h.lights : mat.role == 1u ? 2u : 1u;
        if (row.caster) {
            casters |= 1u << i;
            passes += 6u * std::popcount(h.shadow_mask);
        }
        draws += passes;view += triangles;submitted += triangles*passes;
        placements += factored ? row.count : std::uint64_t{geo.placements}*row.count;
        next += row.count;
        used_geometry |= 1u << row.geometry;used_materials |= 1u << row.material;
        shape.batches.push_back(row);
    }
    const auto all_poses = h.model_count == 32u ? 0xfffffffeu : (1u << h.model_count)-2u;
    return draws == h.draws && placements == h.placements && view == h.view_triangles &&
        submitted == h.submitted_triangles && casters == h.caster_mask && next == h.instance_count &&
        used_geometry+1u == (1u << h.geometry_count) && used_materials+1u == (1u << h.material_count) &&
        poses == all_poses;
}

bool ReadRetainedV12Rows(const ParameterRecord& parameter, const RetainedV12Shape& shape,
                        std::vector<RetainedRow>& rows) {
    const auto& h = shape.window;
    std::map<std::uint32_t, std::uint32_t> root_ids, resource_ids;
    std::set<std::uint32_t> shaders;
    auto bind = [](auto& map, std::uint32_t local, std::uint32_t actual) {
        if (!actual) return false;
        if (const auto found = map.find(local); found != map.end()) return found->second == actual;
        if (std::any_of(map.begin(), map.end(), [&](const auto& pair) { return pair.second == actual; })) return false;
        return map.emplace(local, actual).second;
    };
    if (!bind(resource_ids,1u,1u) || !bind(resource_ids,2u,2u) || !bind(resource_ids,10u,h.table) ||
        !bind(resource_ids,166u,h.spatial_resource) || !bind(resource_ids,172u,shape.pose_recipe) ||
        !bind(resource_ids,124u,shape.image_a) || !bind(resource_ids,125u,shape.image_b)) return false;
    for (auto i = 0u; i < shape.geometry.size(); ++i)
        if (!bind(resource_ids,150u+i,shape.geometry[i].recipe)) return false;
    for (auto i = 0u; i < shape.images.size(); ++i)
        if (!bind(resource_ids,100u+3u*i,shape.images[i].id)) return false;
    auto add = [&](std::uint32_t batch, std::uint32_t role, std::uint32_t light, std::uint32_t face,
                   std::uint32_t depth, std::uint32_t root, std::uint32_t state, std::uint32_t image) {
        const auto i = static_cast<std::uint32_t>(rows.size());
        if (i >= h.draws) return false;
        const auto data = parameter.value.data() + 4u*h.draw_offset + 128u*i;
        std::array<std::uint32_t,31> w{};
        for (auto j = 0u; j < w.size(); ++j) w[j] = ReadU32(data+4u*j);
        if (ReadU32(data+124u)) return false;
        const auto& entry = shape.batches[batch];const auto& geometry = shape.geometry[entry.geometry];
        const auto& m = shape.materials[entry.material];
        if (w[0] != i || w[1] != 1u || w[2] != role || w[3] != i || w[4] != image ||
            w[8] != geometry.first || w[9] != geometry.vertices || w[10] || w[11] != 3u*h.stored_triangles ||
            w[13] || w[14] != entry.count || w[20] != state || w[21] != m.id ||
            w[22] != (image==kNoRetainedValue ? 0u : shape.images[image].id) ||
            w[23] != light || w[24] != face || w[25] != 1u || w[26] != h.table || w[27] != entry.geometry ||
            w[28] != geometry.source_pass || w[29] != batch || w[30] != entry.material ||
            !w[15] || !w[16] || !shaders.insert(w[15]).second || !shaders.insert(w[16]).second ||
            !bind(resource_ids,1000u+i,w[5]) || !bind(resource_ids,12u,w[6])|| !bind(resource_ids,13u,w[7]) ||
            !bind(resource_ids,15u,w[12]) || !bind(resource_ids,role==1u?22u:20u,w[18]) ||
            !bind(resource_ids,depth,w[19]) || !bind(root_ids,root,w[17])) return false;
        rows.push_back({w[0],w[1],w[2],w[3],w[4],w[5],w[6],w[7],w[8],w[9],w[10],w[11],w[12],w[13],w[14],
            w[15],w[16],w[17],w[18],w[19],w[20],w[21],w[22],w[23],w[24],w[25],w[26],w[27],w[28],w[29],w[30]});
        return true;
    };
    auto light_root = [&](std::uint32_t light) {
        return h.shadow_mask & (1u<<light) ? 83u+std::popcount(h.shadow_mask&((1u<<light)-1u)) : 82u;
    };
    for (auto light = 0u; light < h.lights; ++light) {
        if (!(h.shadow_mask&(1u<<light))) continue;
        const auto depth = 40u+6u*std::popcount(h.shadow_mask&((1u<<light)-1u));
        for (auto face = 0u; face < 6u; ++face)
            for (auto i = 0u; i < h.batch_count; ++i)
                if (shape.batches[i].caster && !add(i,1u,light+1u,face,depth+face,81u,0x183u,kNoRetainedValue)) return false;
    }
    for (auto i = 0u; i < h.batch_count; ++i) {
        const auto& m = shape.materials[shape.batches[i].material];
        if (m.role != 3u && !add(i,2u,0u,0u,21u,80u,m.cull?0x184u:0x180u,kNoRetainedValue)) return false;
    }
    for (auto light = 0u; light < h.lights; ++light)
        for (auto i = 0u; i < h.batch_count; ++i) {
            const auto& m = shape.materials[shape.batches[i].material];
            if (!m.role && !add(i,3u,light+1u,0u,21u,light_root(light),m.specular?0x187u:0x181u,kNoRetainedValue)) return false;
        }
    constexpr std::array<std::uint32_t,8> image_roots{90u,91u,92u,93u,94u,95u,101u,102u};
    for (auto i = 0u; i < h.batch_count; ++i) {
        const auto& m = shape.materials[shape.batches[i].material];
        if (m.role < 2u && !add(i,4u,0u,0u,21u,image_roots[m.image],m.cull?0x185u:0x182u,m.image)) return false;
    }
    for (auto i = 0u; i < h.batch_count; ++i) {
        const auto& m = shape.materials[shape.batches[i].material];
        if (m.role == 3u && !add(i,6u,0u,0u,21u,image_roots[m.image],0x186u,m.image)) return false;
    }
    return rows.size() == h.draws;
}
