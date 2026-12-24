// RPT7 revision 2 and RPT8 revision 1: checked directory and presentation admission.
// Included after RasterPart; no source evaluator or producer data is trusted.
struct RasterHierarchyTable {
    std::array<std::uint32_t, 36u> header{};
    std::array<std::vector<std::array<std::uint32_t, 8u>>, 6u> directory;
    std::vector<std::array<std::uint32_t, 20u>> draws;
    std::vector<RasterPart> parts;
    std::optional<RasterSkinBank> skin;
    std::array<std::uint32_t, 4u> viewport{};
    std::array<std::uint32_t, 3u> denominator{};
};

bool ReadRasterHierarchyTable(const ParameterRecord& p, RasterHierarchyTable& out) {
    out = {};
    const auto& data = p.value;
    const bool skinned = p.type == kRasterSkinPartsType;
    const auto header_bytes = skinned ? 208u : 144u;
    if (!IsRasterHierarchyPartsType(p.type) || data.size() < header_bytes ||
        data.size() > (skinned ? kRasterSkinTableBytes : kRasterHierarchyTableBytes) || data.size()%4u) return false;
    auto& h = out.header;
    for (std::size_t i = 0u; i < h.size(); ++i) h[i] = ReadU32(data.data()+4u*i);
    if (h[0] != (skinned ? 0x38545052u : 0x37545052u) || h[1] != (skinned ? 1u : 2u) || h[2] != data.size() || !h[3] ||
        h[15] != 1024u || h[16] != 1024u || h[34] || h[35] || p.parameter_id != h[3] ||
        p.name != "nw.buffer.init."+std::to_string(h[3]) || p.phase != "initialization" ||
        p.component_count != data.size()/4u || p.timeline_start_frame || p.timeline_end_frame ||
        p.timeline_step || p.timeline_interpolation != "none") return false;
    constexpr std::array<std::uint32_t, 7u> limits{4u,12u,8u,8u,8u,4u,64u};
    for (std::size_t i = 0u; i < limits.size(); ++i) if (!h[4u+i] || h[4u+i] > limits[i]) return false;
    if (h[7] < h[4] || h[7] > 2u*h[4] || h[8] > h[7] || !h[11] || h[11] > 8u || h[12] > 2u) return false;
    if (h[13] < 2u || h[13] > 8192u || h[14] < 2u || h[14] > 8192u ||
        !h[32] || h[32] > 65535u || !h[33] || h[33] > 65535u) return false;
    auto gcd = [](std::uint32_t a, std::uint32_t b) {
        while (b) { const auto r = a%b; a = b; b = r; }
        return a;
    };
    if (gcd(h[32],h[33]) != 1u) return false;
    for (const auto i : {17u,18u}) if (h[i] < 2u || h[i] > 512u || (h[i]&(h[i]-1u))) return false;
    const auto w = std::min<std::uint64_t>(h[13], std::uint64_t(h[14])*h[32]/h[33]);
    const auto height = std::min<std::uint64_t>(h[14], std::uint64_t(h[13])*h[33]/h[32]);
    if (!w || !height) return false;
    const auto gx = gcd(gcd(static_cast<std::uint32_t>(w),1024u),h[17]);
    const auto gy = gcd(gcd(static_cast<std::uint32_t>(height),1024u),h[18]);
    const auto dx = 2u*w/gx, dy = 2u*height/gy;
    if (!dx || !dy || dx*dy > (1ull<<24u)) return false;
    out.viewport = {static_cast<std::uint32_t>((h[13]-w)/2u), static_cast<std::uint32_t>((h[14]-height)/2u),
                    static_cast<std::uint32_t>(w), static_cast<std::uint32_t>(height)};
    out.denominator = {static_cast<std::uint32_t>(dx),static_cast<std::uint32_t>(dy),static_cast<std::uint32_t>(dx*dy)};
    std::set<std::uint32_t> owners;
    auto owner = [&](std::uint32_t id) { return id && owners.insert(id).second; };
    if (!owner(h[3])) return false;
    for (std::size_t i = 19u; i <= 24u; ++i) if (!owner(h[i])) return false;
    if (skinned) {
        const auto word = [&](std::size_t i) { return ReadU32(data.data()+4u*i); };
        RasterSkinBank skin{word(36u),word(37u),word(38u),word(44u),
            {word(39u),word(40u),word(41u),word(42u),word(43u)},
            {word(45u),word(46u),word(47u),word(48u),word(49u)}};
        if (skin.ordinal >= h[4] || !owner(skin.recipe) || !owner(skin.scratch) || !skin.root ||
            !skin.counts.Valid() || word(50u) != skin.counts.ScratchWords() || word(51u)) return false;
        out.skin = skin;
    }
    std::uint32_t offset = header_bytes;
    for (std::size_t section = 0u; section < 7u; ++section) {
        const auto count = h[4u+section], stride = section == 6u ? 80u : 32u;
        if (h[25u+section] != offset || offset+stride*count > data.size()) return false;
        for (std::uint32_t i = 0u; i < count; ++i) {
            if (section == 6u) {
                std::array<std::uint32_t,20u> row{};
                for (std::size_t col = 0u; col < row.size(); ++col) row[col] = ReadU32(data.data()+offset+stride*i+4u*col);
                if (row[0] != i) return false;
                out.draws.push_back(row);
                out.parts.push_back({row[0],row[1],row[2],row[3],row[4],row[5],row[6],row[7],
                                     row[8],row[9],row[10],row[11],row[12],row[13],row[14],row[15]});
            } else {
                std::array<std::uint32_t,8u> row{};
                for (std::size_t col = 0u; col < row.size(); ++col) row[col] = ReadU32(data.data()+offset+stride*i+4u*col);
                if (row[0] != i) return false;
                out.directory[section].push_back(row);
            }
        }
        offset += stride*count;
    }
    if (offset != data.size()) return false;
    const auto& prototypes = out.directory[0]; const auto& scenes = out.directory[1];
    const auto& groups = out.directory[2]; const auto& materials = out.directory[3];
    const auto& images = out.directory[4]; const auto& lights = out.directory[5];
    for (const auto& r : prototypes) {
        if (!owner(r[1]) || !owner(r[2]) || r[6] || r[7]) return false;
        if (out.skin && r[0] == out.skin->ordinal) {
            const auto& counts = out.skin->counts;
            if (r[5] != 1u || r[3] != counts.Vertices() || r[4] != 6u*counts.corners) return false;
        } else if (r[3] < 3u || r[3] > 65536u || r[4] < 3u || r[4] > 98304u ||
                   r[4]%3u || (r[5] != 2u && r[5] != 3u)) return false;
    }
    std::array<std::uint32_t,12u> stage_paths{};
    std::uint32_t total_stages = 0u;
    std::set<std::uint32_t> scene_banks;
    for (std::size_t i = 0u; i < scenes.size(); ++i) {
        const auto& r = scenes[i];
        if (r[1] > i || !r[2] || r[2] > 3u || r[3] > 3u || r[7] ||
            r[6] != (r[1] ? scenes[r[1]-1u][6]+1u : 1u) || r[6] > 4u ||
            (r[4] ? !r[5] || r[5] > 32u : r[5] != 0u)) return false;
        if (r[1] && (scenes[r[1]-1u][4] || scenes[r[1]-1u][5])) return false;
        stage_paths[i] = r[2]+(r[1] ? stage_paths[r[1]-1u] : 0u);
        if (stage_paths[i] > 8u) return false;
        total_stages += r[2];
        if (r[4]) scene_banks.insert(r[4]);
    }
    if (total_stages > 24u) return false;
    std::array<std::pair<std::uint32_t,std::uint32_t>,4u> material_spans{};
    std::uint32_t material_at = 0u;
    for (std::uint32_t proto = 0u; proto < h[4]; ++proto) {
        const auto first = material_at;
        while (material_at < materials.size() && materials[material_at][3] == proto) {
            if (materials[material_at][4] != material_at-first) return false;
            ++material_at;
        }
        if (material_at-first < 1u || material_at-first > 2u) return false;
        material_spans[proto] = {first, material_at-first};
    }
    if (material_at != materials.size()) return false;
    std::set<std::uint32_t> used_images;
    for (const auto& m : materials) {
        if (m[1] >= images.size() || m[2] != images[m[1]][1] || m[6] > 1u || m[7] > 0xffffffu ||
            m[5] > 0x3fu || (m[5]&3u) > 2u || (m[5]>>4u) > 2u || (m[5]&12u) == 8u) return false;
        used_images.insert(m[1]);
    }
    if (used_images.size() != images.size()) return false;
    for (const auto& image : images) {
        auto iw = image[2], ih = image[3];
        if (!owner(image[1]) || iw < 2u || iw > 256u || ih < 2u || ih > 256u ||
            (iw&(iw-1u)) || (ih&(ih-1u)) || !image[6] || image[6] > 4u || image[7] != (image[6] != 1u ? 1u : 0u)) return false;
        auto levels = 1u, texels = iw*ih;
        while (iw > 1u || ih > 1u) { iw = (std::max)(1u,iw/2u); ih = (std::max)(1u,ih/2u); ++levels; texels += iw*ih; }
        if (image[4] != levels || image[5] != texels) return false;
    }
    for (const auto& light : lights) if ((light[1] != 1u && (skinned || light[1] != 2u)) || !light[2] || light[2] > 0xffffffu ||
        light[3] || light[4] || light[5] || light[6] || light[7]) return false;
    std::set<std::uint32_t> used_scenes, used_prototypes, leaves, group_banks, shaders, roots;
    if (out.skin) {
        roots.insert(out.skin->root);
        for (const auto id : out.skin->shaders) if (!id || !shaders.insert(id).second) return false;
    }
    auto next_draw = 0u, placements = 0u;
    for (const auto& g : groups) {
        if (g[1] >= prototypes.size() || g[2] >= scenes.size() || g[3] != material_spans[g[1]].first ||
            g[4] != material_spans[g[1]].second || g[5] != next_draw || !owner(g[7]) ||
            g[7] != scenes[g[2]][4] || g[6] != g[4]*scenes[g[2]][5] || !leaves.insert(g[2]).second) return false;
        group_banks.insert(g[7]); used_prototypes.insert(g[1]);
        for (auto scene = g[2];;) { used_scenes.insert(scene); if (!scenes[scene][1]) break; scene = scenes[scene][1]-1u; }
        const auto& prototype = prototypes[g[1]];
        for (std::uint32_t instance = 0u; instance < scenes[g[2]][5]; ++instance) {
            if (next_draw+g[4] > out.draws.size()) return false;
            const auto arg = out.draws[next_draw][1];
            if (!owner(arg)) return false;
            for (std::uint32_t pass = 0u; pass < g[4]; ++pass) {
                const auto& d = out.draws[next_draw]; const auto& m = materials[g[3]+pass];
                if (d[0] != next_draw || d[1] != arg || d[2] != prototype[1] || d[3] != prototype[2] ||
                    d[4] || d[5] != prototype[4] || d[6] || d[7] != prototype[3] || d[8] != g[7] ||
                    d[9] != instance || d[10] != 1u || d[14] != m[2] || d[15] != g[0] || d[16] != g[1] ||
                    d[17] != m[0] || d[18] != g[2] || d[19] != pass ||
                    !d[11] || !shaders.insert(d[11]).second || !d[12] || !shaders.insert(d[12]).second ||
                    !d[13] || !roots.insert(d[13]).second) return false;
                ++next_draw;
            }
            ++placements;
        }
    }
    return next_draw == out.draws.size() && placements <= 32u && scene_banks == group_banks &&
        used_scenes.size() == scenes.size() && used_prototypes.size() == prototypes.size();
}

bool RasterHierarchyFrame(const std::vector<Instruction>& frame, std::size_t begin, std::size_t end,
                          std::uint32_t color, std::uint32_t depth, const RasterHierarchyTable& table,
                          const RasterResources& resources, const RasterRoots& roots, const RasterShaders& shaders,
                          const std::map<std::uint32_t, RasterPipeline>& pipelines, RasterOwnership& proof,
                          std::set<std::uint32_t>& used_roots, std::set<std::uint32_t>& used_shaders,
                          std::set<std::uint32_t>& independent, std::vector<std::uint32_t>& images,
                          std::size_t& pos) {
    using T = RasterType;
    const auto& h = table.header;
    if (h[19] != 1u || h[20] != 2u || h[21] != color || h[22] != depth) return false;
    auto storage = [&](std::uint32_t id, std::uint32_t slot, std::uint64_t size) -> const ResourceDescriptor* {
        const auto it = resources.find(id);
        if (it == resources.end() || !RasterHierarchyDescriptorShape(*it->second) ||
            it->second->binding_slot != slot || it->second->size_bytes != size) return nullptr;
        independent.insert(id);
        return it->second;
    };
    for (const auto& p : table.directory[0]) {
        if (p[5] == 1u) {
            independent.insert({p[1],p[2],table.skin->recipe,table.skin->scratch});
            continue; // typed actor descriptors and extents were admitted with its immutable bank
        }
        const auto v = resources.find(p[1]), i = resources.find(p[2]);
        if (v == resources.end() || i == resources.end() || !RasterCageDescriptorShape(*v->second) ||
            !RasterCageDescriptorShape(*i->second) || v->second->binding_slot != 29u || i->second->binding_slot != 30u ||
            v->second->size_bytes != 32ull*p[3] || i->second->size_bytes != 4ull*p[4]) return false;
        independent.insert({p[1],p[2]});
    }
    for (const auto& g : table.directory[2]) if (!storage(g[7],9u+g[0],80ull*table.directory[1][g[2]][5])) return false;
    for (const auto& i : table.directory[4]) {
        if (!storage(i[1],32u+i[0],4ull*i[5])) return false;
        images.push_back(i[1]);
    }
    std::set<std::uint32_t> arguments;
    for (const auto& p : table.parts) if (arguments.insert(p.arguments).second) {
        const auto r = storage(p.arguments,17u,20u);
        if (!r || r->name != "draw_args"+std::to_string(arguments.size()-1u)) return false;
    }
    pos = 3u;
    if (table.skin) {
        if (!RasterSkinFrame(frame,begin+pos,end,*table.skin,table.directory[0][table.skin->ordinal][1],
                             roots,shaders,proof,used_roots,used_shaders)) return false;
        pos += kRasterSkinFrameOps;
    }
    std::pair<std::uint32_t,std::uint32_t> previous{};
    for (std::size_t i = 0u; i < table.parts.size(); ++i) {
        const auto& p = table.parts[i];
        const auto root = roots.find(p.root); const auto pipeline = pipelines.find(p.vs);
        if (root == roots.end() || pipeline == pipelines.end()) return false;
        const auto& ps = pipeline->second;
        if (ps.pixel != p.ps || ps.root != p.root || ps.color != color || ps.depth != depth ||
            ps.state != table.directory[3][table.draws[i][17]][5] ||
            !RasterRoot(*root->second,kRasterSurface,{{"time","cbv",0u},{"material","srv",0u},{"instance","srv",2u}},5u)) return false;
        const std::pair<std::uint32_t,std::uint32_t> mesh{p.vertex,p.index};
        if (begin+pos+6u+(mesh != previous ? 1u : 0u) > end) return false;
        if (mesh != previous) {
            if (!RasterExact(frame[begin+pos],"frame.set_indexed_mesh",{{T::ResourceRef,p.vertex},{T::ResourceRef,p.index}})) return false;
            previous = mesh; ++pos;
        }
        if (!RasterExact(frame[begin+pos],"frame.set_graphics_root_signature",{{T::RootSignatureRef,p.root}}) ||
            !RasterExact(frame[begin+pos+1u],"frame.set_graphics_root_constants",{{T::U32,0u},{T::ResourceRef,1u},{T::U32,1u}}) ||
            !RasterExact(frame[begin+pos+2u],"frame.set_graphics_descriptor_table",{{T::U32,1u},{T::String,0u,"cbv_srv_uav"},{T::ResourceRef,p.material}}) ||
            !RasterExact(frame[begin+pos+3u],"frame.set_graphics_descriptor_table",{{T::U32,2u},{T::String,0u,"cbv_srv_uav"},{T::ResourceRef,p.instance}}) ||
            !RasterExact(frame[begin+pos+4u],"frame.set_graphics_pipeline",{{T::ShaderRef,p.vs}}) ||
            !RasterExact(frame[begin+pos+5u],"frame.execute_indirect",{{T::ResourceRef,p.arguments},{T::U32,1u}})) return false;
        proof.bindings.insert({p.root,0u,1u}); proof.bindings.insert({p.root,1u,p.material}); proof.bindings.insert({p.root,2u,p.instance});
        used_roots.insert(p.root); used_shaders.insert({p.vs,p.ps}); pos += 6u;
    }
    return true;
}
