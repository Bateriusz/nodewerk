// RDL7 ordered-surface ownership. The canonical table is reconstructed from
// bounded header/role data; package-local identifiers remain relocatable.
struct RetainedSurfacePrototype {
    RetainedPrototypeRecipeBinding packet{};
    std::uint32_t resource = 0u;
};
using RetainedSurfacePrototypes = std::array<RetainedSurfacePrototype, 2u>;

struct RetainedSurfaceIds {
    std::map<std::uint32_t, std::uint32_t> resources{{0u, 0u}, {1u, 1u}, {2u, 2u}};
    std::map<std::uint32_t, std::uint32_t> roots, shaders;
    static bool Bind(std::map<std::uint32_t, std::uint32_t>& ids, std::uint32_t local, std::uint32_t actual) {
        const auto found = ids.find(local);
        if (found != ids.end()) return found->second == actual;
        if (!actual || std::any_of(ids.begin(), ids.end(), [&](const auto& pair) { return pair.second == actual; })) return false;
        ids.emplace(local, actual);
        return true;
    }
    bool Resource(std::uint32_t local, std::uint32_t actual) { return Bind(resources, local, actual); }
    bool Root(std::uint32_t local, std::uint32_t actual) { return Bind(roots, local, actual); }
    std::uint32_t R(std::uint32_t local) const { const auto it = resources.find(local); return it == resources.end() ? 0u : it->second; }
    std::uint32_t S(std::uint32_t local) const { const auto it = roots.find(local); return it == roots.end() ? 0u : it->second; }
    bool Row(const std::array<std::uint32_t, 30u>& expected, const RetainedRow& r) {
        const std::array<std::uint32_t, 30u> actual{r.id, r.phase, r.role, r.order, r.image,
            r.arguments, r.vertex, r.index, r.first_index, r.index_count, r.first_vertex, r.vertex_count,
            r.pose, r.first_instance, r.instance_count, r.vs, r.ps, r.root, r.color, r.depth, r.state,
            r.material, r.retained, r.light, r.face, r.clock, r.table, r.receiver, r.source_pass, r.batch};
        for (auto i = 0u; i < actual.size(); ++i) {
            switch (i) {
            case 5: case 6: case 7: case 12: case 18: case 19: case 22: case 25: case 26:
                if (!Resource(expected[i], actual[i])) return false;
                break;
            case 15: case 16: if (!Bind(shaders, expected[i], actual[i])) return false; break;
            case 17: if (!Root(expected[i], actual[i])) return false; break;
            default: if (expected[i] != actual[i]) return false;
            }
        }
        return true;
    }
};

constexpr std::array<std::uint32_t, 4u> kRetainedSurfaceImages{14u, 17u, 23u, 26u};

bool RetainedSurfaceRows(RetainedProgram& p, std::uint32_t table, const std::vector<RetainedRow>& rows,
                         const RetainedSurfaceShape& shape, const RetainedRecipeBank& recipes,
                         const RetainedSurfacePrototypes& prototypes, RetainedSurfaceIds& ids) {
    if (!ids.Resource(10u, table) || !p.Storage(table, p.InitFamily(), 0u, 128u + 128u * rows.size())) return false;
    const auto casters = std::popcount(shape.caster_mask), shadows = std::popcount(shape.shadow_mask);
    const auto first = 6u * shadows * casters;
    const auto& ambient = rows[first];
    const auto& aux = rows[first + 1u];
    if (ambient.material == aux.material || ambient.material > 65535u || aux.material > 65535u ||
        ambient.source_pass > 65535u || aux.source_pass > 65535u) return false;
    std::array<std::uint32_t, 3u> category_material{};
    std::array<bool, 3u> category_used{};
    std::uint64_t surface_instances = 0u, view = std::uint64_t(shape.triangles[0]) + shape.triangles[1];
    std::uint32_t previous = 0u;
    for (auto i = rows.size() - shape.batches; i < rows.size(); ++i) {
        const auto& r = rows[i];
        const bool box = r.receiver == 2u;
        if ((box && (r.role != 5u || r.instance_count != 1u || r.source_pass)) ||
            (!box && (r.receiver != 3u || r.role != 6u || !r.instance_count || r.instance_count > 32u || r.source_pass > 1u)) ||
            r.material > 65535u) return false;
        const auto category = box ? 0u : r.source_pass + 1u;
        if (category < previous || (category_used[category] && category_material[category] != r.material)) return false;
        previous = category;
        category_used[category] = true;
        category_material[category] = r.material;
        surface_instances += r.instance_count;
        view += std::uint64_t(shape.triangles[r.receiver]) * r.instance_count;
    }
    if (!std::all_of(category_used.begin(), category_used.end(), [](bool x) { return x; }) ||
        std::set<std::uint32_t>{ambient.material, aux.material, category_material[0], category_material[1], category_material[2]}.size() != 5u ||
        surface_instances != shape.instances || view > 131072u) return false;
    std::uint64_t primitive_count = 2u, placements = surface_instances;
    for (auto i = 0u; i < 2u; ++i) {
        const auto& g = recipes.producers[i];
        const auto& proto = prototypes[i];
        if (g.role != 3u || g.ordinal != i || g.table != table || g.Count(RecipeWork) != shape.triangles[i] ||
            !ids.Resource(150u + i, g.resource) || !ids.Resource(152u + i, proto.resource) ||
            proto.packet.owner != table || proto.packet.ordinal != i + 2u || proto.packet.kind != i + 1u ||
            proto.packet.triangles != shape.triangles[i + 2u]) return false;
        primitive_count += g.Count(RecipePrimitive);
        placements += g.Count(RecipePlacement);
    }
    if (recipes.receiver.resource || primitive_count > 64u || placements > 2048u) return false;
    std::array<std::uint32_t, 4u> first_index{};
    std::uint32_t vertices = 0u;
    for (auto i = 0u; i < 4u; ++i) { first_index[i] = vertices; vertices += 3u * shape.triangles[i]; }
    std::uint32_t at = 0u;
    std::uint64_t charged = 0u;
    auto row = [&](std::uint32_t proto, std::uint32_t material, std::uint32_t pass, std::uint32_t role,
                   std::uint32_t root, std::uint32_t state, std::uint32_t light = 0u,
                   std::uint32_t face = 0u, std::uint32_t image = kNoRetainedValue,
                   std::uint32_t depth = 21u, std::uint32_t batch = kNoRetainedValue, std::uint32_t count = 1u) {
        if (at >= rows.size()) return false;
        const std::array<std::uint32_t, 30u> expected{at, 1u, role, at, image, 1000u + at, 12u, 13u,
            first_index[proto], 3u * shape.triangles[proto], 0u, vertices, 0u, 0u, count,
            2000u + 2u * at, 2001u + 2u * at, root, role == 1u ? 22u : 20u, depth, state,
            material, image == kNoRetainedValue ? 0u : kRetainedSurfaceImages[image], light, face, 1u, 10u, proto, pass, batch};
        charged += std::uint64_t(shape.triangles[proto]) * count;
        return ids.Row(expected, rows[at++]);
    };
    std::uint32_t dense = 0u;
    for (auto light = 0u; light < shape.lights; ++light) {
        if (!(shape.shadow_mask & (1u << light))) continue;
        for (auto face = 0u; face < 6u; ++face) for (auto group = 0u; group < 2u; ++group) {
            if (!(shape.caster_mask & (1u << group))) continue;
            const auto& source = rows[first + group];
            if (!row(group, source.material, source.source_pass, 1u, 54u, 0x103u,
                     light + 1u, face, kNoRetainedValue, 40u + 6u * dense + face)) return false;
        }
        ++dense;
    }
    for (auto group = 0u; group < 2u; ++group) {
        const auto& source = rows[first + group];
        if (!row(group, source.material, source.source_pass, 2u, 55u, 0x104u)) return false;
    }
    dense = 0u;
    for (auto light = 0u; light < shape.lights; ++light) {
        const auto root = (shape.shadow_mask & (1u << light)) ? 57u + dense++ : 56u;
        for (auto group = 0u; group < 2u; ++group) {
            const auto& source = rows[first + group];
            if (!row(group, source.material, source.source_pass, 3u, root, 0x105u, light + 1u)) return false;
        }
    }
    for (auto group = 0u; group < 2u; ++group) {
        const auto& source = rows[first + group];
        if (!row(group, source.material, source.source_pass, 4u, 65u + group, 0x106u, 0u, 0u, group)) return false;
    }
    for (auto batch = 0u; batch < shape.batches; ++batch) {
        const auto& source = rows[at];
        const bool box = source.receiver == 2u;
        const auto image = box ? kNoRetainedValue : 2u + source.source_pass;
        if (!row(source.receiver, source.material, source.source_pass, box ? 5u : 6u,
                 box ? 55u : 65u + image, box ? 0x100u : 0x108u, 0u, 0u, image, 21u, batch, source.instance_count)) return false;
    }
    if (at != rows.size() || charged != shape.charged || !p.Storage(ids.R(12u), p.InitFamily(), 2u, 32ull * vertices) ||
        !p.Storage(ids.R(13u), p.InitFamily(), 3u, 4ull * vertices)) return false;
    const auto color = p.Storage(ids.R(20u), p.SurfaceFamily(), 0u), depth = p.Storage(ids.R(21u), p.SurfaceFamily(), 1u);
    if (!color || !depth || color->width != depth->width || color->height != depth->height ||
        p.resources.at(2u)->size_bytes != 16ull * color->width * color->height) return false;
    for (const auto& r : rows) if (!p.Storage(r.arguments, p.InitFamily(), 7u, 20u)) return false;
    return true;
}

bool RetainedSurfaceInit(const Package& package, RetainedProgram& p, std::uint32_t table,
                         const std::vector<RetainedRow>& rows, const RetainedSurfaceShape& shape,
                         const RetainedSurfacePrototypes& prototypes, RetainedSurfaceIds& ids,
                         const RetainedCreation& creations, const std::map<std::uint32_t, std::size_t>& uploads,
                         std::size_t& first, std::uint32_t& attenuation) {
    using T = RasterType;
    const auto& init = package.initialization;
    for (auto i = uploads.at(table) + 1u; i + 1u < init.size(); ++i) {
        if (RasterExact(init[i + 1u], "init.set_descriptor_table", {{T::U32, 0u}, {T::String, 0u, "cbv_srv_uav"}, {T::ResourceRef, table}})) {
            first = i; break;
        }
    }
    if (!first) return false;
    RetainedCursor cursor{init, first, init.size(), p};
    std::uint32_t args_root = 0u, atten_root = 0u, group_root = 0u, prototype_root = 0u;
    for (const auto& r : rows) {
        auto args = r.arguments;
        if (!cursor.InitCompute("RetainedArgsCS", args_root,
                {{"draw_table", "srv", 0u, table}, {"arguments", "uav", 0u, args}}, 1u, 1u)) return false;
    }
    if (!ids.Root(50u, args_root) ||
        !cursor.InitCompute("RetainedAttenuationCS", atten_root, {{"attenuation", "uav", 0u, attenuation}}, 32768u) ||
        !ids.Root(52u, atten_root) || !ids.Resource(11u, attenuation) || !p.Storage(attenuation, p.InitFamily(), 1u, 131072u)) return false;
    auto vertex = ids.R(12u), index = ids.R(13u);
    for (auto i = 0u; i < 4u; ++i) {
        auto recipe = ids.R(150u + i);
        if (i < 2u) {
            if (!cursor.InitCompute("RetainedStaticGroupCS", group_root, {{"vertices", "uav", 0u, vertex},
                    {"indices", "uav", 1u, index}, {"draw_table", "srv", 1u, table}, {"geometry_recipe", "srv", 0u, recipe}},
                    3u * shape.triangles[i])) return false;
        } else if (!cursor.InitCompute(i == 2u ? "RetainedBoxCS" : "RetainedSphereCS", prototype_root,
                {{"vertices", "uav", 0u, vertex}, {"indices", "uav", 1u, index}, {"draw_table", "srv", 1u, table},
                 {"retained_prototype", "srv", 0u, recipe}}, 64u)) return false;
        if (!creations.resources.count(recipe) || !uploads.count(recipe) ||
            creations.resources.at(recipe) >= uploads.at(recipe) || uploads.at(recipe) >= first ||
            !p.Storage(recipe, p.InitFamily(), i < 2u ? kRetainedGeometryRecipeSlot : kRetainedPrototypeRecipeSlot,
                       i < 2u ? 0u : prototypes[i - 2u].packet.byte_size) ||
            !p.proof.initialization.insert(uploads.at(recipe)).second) return false;
    }
    if (!ids.Root(51u, group_root) || !ids.Root(53u, prototype_root)) return false;
    for (auto i = 0u; i < 4u; ++i) {
        const auto start = cursor.pos;
        const auto image = kRetainedSurfaceImages[i];
        if (!RetainedImageChain(cursor, shape.images[i], ids.R(image)) || start + 3u >= init.size()) return false;
        // RetainedImageChain independently verifies each root and the exact
        // three descriptors. Capture their bank-local ownership afterwards.
        if (!ids.Root(61u + i, init[start].operands[0].u32) ||
            !ids.Resource(image + 1u, init[start + 1u].operands[2].u32) ||
            !ids.Resource(image + 2u, init[start + 2u].operands[2].u32)) return false;
    }
    for (auto i = first; i < cursor.pos; ++i) p.proof.initialization.insert(i);
    p.proof.initialization.insert(uploads.at(table));
    return true;
}

bool RetainedSurfaceFrame(const std::vector<Instruction>& frame, RetainedProgram& p,
                          const std::vector<RetainedRow>& rows, const RetainedSurfaceShape& shape,
                          RetainedSurfaceIds& ids, std::uint32_t attenuation, std::size_t begin, std::size_t end) {
    using T = RasterType;
    auto clock = 1u, output = 2u;
    RetainedCursor cursor{frame, begin, end, p};
    if (!cursor.Exact("frame.set_timeline", {{T::U32, 1u}, {T::U64, 0u}})) return false;
    const auto casters = std::popcount(shape.caster_mask);
    const auto shadow_count = 6u * std::popcount(shape.shadow_mask);
    std::array<std::uint32_t, 24u> depths{};
    std::uint32_t shadow_color = ids.R(22u), at = 0u;
    const auto& ambient = rows[shadow_count * casters];
    for (auto face = 0u; face < shadow_count; ++face) {
        if (cursor.pos >= end || !RasterSignature(frame[cursor.pos], "frame.set_render_targets", {T::ResourceRef, T::ResourceRef})) return false;
        const auto& args = frame[cursor.pos].operands;
        if (!ids.Resource(22u, args[0].u32) || !ids.Resource(40u + face, args[1].u32)) return false;
        shadow_color = ids.R(22u); depths[face] = ids.R(40u + face);
        auto target = ambient; target.color = shadow_color; target.depth = depths[face];
        if (!p.Storage(shadow_color, p.SurfaceFamily(), 2u, 1048576u) ||
            !p.Storage(depths[face], p.SurfaceFamily(), 3u, 1048576u) || !cursor.Targets("frame", target)) return false;
        for (auto caster = 0; caster < casters; ++caster) {
            const auto& row = rows[at++]; auto root = row.root;
            if (!cursor.Root("frame", p.SurfaceFamily(), true, root, {{"time", "cbv", 0u, clock}}) || !cursor.Draw("frame", row)) return false;
        }
    }
    for (auto i = 0u; i < shadow_count; ++i) if (!cursor.Barrier(8u, depths[i])) return false;
    if (!cursor.Targets("frame", ambient, true)) return false;
    std::set<std::uint32_t> sampled;
    for (; at < rows.size(); ++at) {
        const auto& row = rows[at]; auto root = row.root;
        if (row.role == 3u) {
            if (shape.shadow_mask & (1u << (row.light - 1u))) {
                const auto dense = std::popcount(shape.shadow_mask & ((1u << (row.light - 1u)) - 1u));
                auto* faces = depths.data() + 6u * dense;
                if (!cursor.Root("frame", p.SurfaceFamily(), true, root, {{"time", "cbv", 0u, clock},
                    {"attenuation", "srv", 1u, attenuation}, {"shadow0", "srv", 2u, faces[0]}, {"shadow1", "srv", 3u, faces[1]},
                    {"shadow2", "srv", 4u, faces[2]}, {"shadow3", "srv", 5u, faces[3]},
                    {"shadow4", "srv", 6u, faces[4]}, {"shadow5", "srv", 7u, faces[5]}})) return false;
            } else if (!cursor.Root("frame", p.SurfaceFamily(), true, root,
                {{"time", "cbv", 0u, clock}, {"attenuation", "srv", 1u, attenuation}})) return false;
        } else if (row.retained) {
            auto image = row.retained;
            if ((sampled.insert(image).second && !cursor.Barrier(8u, image)) ||
                !cursor.Root("frame", p.SurfaceFamily(), true, root, {{"time", "cbv", 0u, clock}, {"image", "srv", 1u, image}})) return false;
        } else if (!cursor.Root("frame", p.SurfaceFamily(), true, root, {{"time", "cbv", 0u, clock}})) return false;
        if (!cursor.Draw("frame", row)) return false;
    }
    std::uint32_t output_root = 0u;
    auto color = ids.R(20u);
    const auto c = p.resources.at(color);
    if (!cursor.Root("frame", p.OutputFamily(), false, output_root,
            {{"time", "cbv", 0u, clock}, {"color", "srv", 0u, color}, {"output", "uav", 0u, output}}) ||
        !ids.Root(69u, output_root) || !cursor.Barrier(4u, output) ||
        !cursor.Dispatch("frame", p.OutputFamily(), "RetainedOutputCS", output_root,
                         (c->width + 7u) / 8u, (c->height + 7u) / 8u, 8u, 8u) || cursor.pos != end) return false;
    const auto expected_resources = 22u + rows.size() + (shadow_count ? 1u + shadow_count : 0u);
    const auto expected_roots = 14u + std::popcount(shape.shadow_mask) +
        (shape.lights > static_cast<std::uint32_t>(std::popcount(shape.shadow_mask)) ? 1u : 0u) +
        (shape.shadow_mask && shape.caster_mask ? 1u : 0u);
    if (p.proof.resources.size() != expected_resources || p.proof.roots.size() != expected_roots ||
        ids.resources.size() != expected_resources + 3u || ids.roots.size() != expected_roots) return false;
    p.proof.bodies.emplace(begin, end);
    return true;
}
