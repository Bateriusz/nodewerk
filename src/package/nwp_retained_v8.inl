// Retained composition ownership. Every directory reference, emitted role and
// operation belongs to the same reconstructed bank; local IDs may relocate.
using RetainedCompositionRecipes = std::array<RetainedRecipe, 4u>;

bool RetainedCompositionRows(RetainedProgram& p, std::uint32_t table, const std::vector<RetainedRow>& rows,
                             const RetainedCompositionShape& shape, const RetainedCompositionRecipes& recipes,
                             RetainedSurfaceIds& ids) {
    if (!ids.Resource(10u, table) || !p.Storage(table, p.InitFamily(), 8u, 4ull * shape.words) ||
        rows.size() != shape.draws) return false;
    p.shell_geometry=shape.shell_ordinal;
    for (auto i = 0u; i < recipes.size(); ++i) {
        const auto& recipe = recipes[i];
        if (i >= shape.geometry_count) {
            if (recipe.resource) return false;
            continue;
        }
        const auto& geometry = shape.geometries[i];
        if(geometry.version==3u) {
            if(recipe.resource || shape.version!=10u || i!=shape.shell_ordinal ||
               geometry.recipe!=shape.shell_resource || !ids.Resource(150u+i,shape.shell_resource))return false;
            continue;
        }
        if (!recipe.resource || recipe.resource != geometry.recipe || recipe.role != 3u || recipe.ordinal != i ||
            recipe.table != table || (recipe.deformed ? 2u : 1u) != geometry.version ||
            recipe.Count(RecipeWork) * 3ull != geometry.vertices || recipe.Count(RecipePrimitive) != geometry.primitives ||
            recipe.Count(RecipePlacement) != geometry.placements || !ids.Resource(150u + i, geometry.recipe)) return false;
    }
    for (auto i = 0u; i < shape.image_count; ++i) {
        const auto& image = shape.images[i];
        if (!ids.Resource(100u + 3u * i, image.resource) || !ids.Resource(101u + 3u * i, image.work_a) ||
            !ids.Resource(102u + 3u * i, image.work_b)) return false;
    }
    if(shape.version==10u && (!shape.shell_resource || !shape.dots_resource ||
       !ids.Resource(160u+shape.dots_ordinal,shape.dots_resource)))return false;
    if (shape.spatial_resource && !ids.Resource(166u, shape.spatial_resource)) return false;
    std::uint32_t at = 0u;
    auto row = [&](std::uint32_t batch, std::uint32_t role, std::uint32_t root, std::uint32_t state,
                   std::uint32_t light = 0u, std::uint32_t face = 0u, std::uint32_t depth = 21u) {
        if (at >= rows.size()) return false;
        const auto& b = shape.batches[batch];
        const auto& g = shape.geometries[b.geometry];
        const auto& m = shape.materials[b.material];
        const auto image = role == 4u ? m.image : kNoRetainedValue;
        const std::array<std::uint32_t, 30u> expected{at, 1u, role, at, image, 1000u + at, 12u, 13u,
            g.first, g.vertices, 0u, 3u * shape.stored_triangles, 0u, 0u, b.count,
            2000u + 2u * at, 2001u + 2u * at, root, role == 1u ? 22u : 20u, depth, state,
            m.id, role == 4u ? 100u + 3u * m.image : 0u, light, face, 1u, 10u, b.geometry, g.source_pass, batch};
        const auto& actual = rows[at++];
        return actual.material_ordinal == b.material && ids.Row(expected, actual);
    };
    std::uint32_t dense = 0u;
    for (auto light = 0u; light < shape.lights; ++light) {
        if (!(shape.shadow_mask & (1u << light))) continue;
        for (auto face = 0u; face < 6u; ++face) for (auto batch = 0u; batch < shape.batch_count; ++batch) {
            if (!shape.batches[batch].caster) continue;
            if (!row(batch, 1u, 81u, 0x183u, light + 1u, face, 40u + 6u * dense + face)) return false;
        }
        ++dense;
    }
    for (auto batch = 0u; batch < shape.batch_count; ++batch) {
        const auto& material = shape.materials[shape.batches[batch].material];
        if (!row(batch, 2u, 80u, material.cull ? 0x184u : 0x180u)) return false;
    }
    dense = 0u;
    for (auto light = 0u; light < shape.lights; ++light) {
        const auto root = (shape.shadow_mask & (1u << light)) ? 83u + dense++ : 82u;
        for (auto batch = 0u; batch < shape.batch_count; ++batch)
            if (!shape.materials[shape.batches[batch].material].role && !row(batch, 3u, root, 0x181u, light + 1u)) return false;
    }
    for (auto batch = 0u; batch < shape.batch_count; ++batch) {
        const auto& material = shape.materials[shape.batches[batch].material];
        if (!row(batch, 4u, 90u + material.image, material.cull ? 0x185u : 0x182u)) return false;
    }
    if (at != rows.size() || !p.Storage(ids.R(12u), p.InitFamily(), 2u, 96ull * shape.stored_triangles) ||
        !p.Storage(ids.R(13u), p.InitFamily(), 3u, 12ull * shape.stored_triangles)) return false;
    const auto color = p.Storage(ids.R(20u), p.SurfaceFamily(), 0u);
    const auto depth = p.Storage(ids.R(21u), p.SurfaceFamily(), 1u);
    if (!color || !depth || color->width != depth->width || color->height != depth->height) return false;
    if ((shape.version == 9u || shape.version == 10u) && (color->width != shape.storage_width || color->height != shape.storage_height)) return false;
    const auto width = (shape.version == 9u || shape.version == 10u) ? shape.present_width : color->width;
    const auto height = (shape.version == 9u || shape.version == 10u) ? shape.present_height : color->height;
    if (p.resources.at(2u)->size_bytes != 16ull * width * height) return false;
    for (const auto& r : rows) if (!p.Storage(r.arguments, p.InitFamily(), 7u, 20u)) return false;
    return true;
}

bool RetainedCompositionInit(const Package& package, RetainedProgram& p, std::uint32_t table,
                             const std::vector<RetainedRow>& rows, const RetainedCompositionShape& shape,
                             RetainedSurfaceIds& ids, const RetainedCreation& creations,
                             const std::map<std::uint32_t, std::size_t>& uploads,
                             std::size_t& first, std::uint32_t& attenuation) {
    using T = RasterType;
    const auto& init = package.initialization;
    const auto prefix="RetainedV"+std::to_string(shape.version);
    if ((shape.version == 9u || shape.version == 10u)) {
        auto extent = [&](std::string_view name, std::uint32_t value) {
            const ParameterRecord* found = nullptr;
            for (const auto& parameter : package.parameters) if (parameter.name == name) {
                if (found) return false;
                found = &parameter;
            }
            return found && found->type == "uint" && found->phase == "initialization" &&
                found->component_count == 1u && found->value.size() == 4u && ReadU32(found->value.data()) == value;
        };
        if (!extent("nw05.present.width", shape.present_width) || !extent("nw05.present.height", shape.present_height)) return false;
    }
    for (auto i = uploads.at(table) + 1u; i + 1u < init.size(); ++i) {
        if (RasterExact(init[i + 1u], "init.set_descriptor_table", {{T::U32, 0u}, {T::String, 0u, "cbv_srv_uav"}, {T::ResourceRef, table}})) {
            first = i; break;
        }
    }
    if (!first) return false;
    RetainedCursor cursor{init, first, init.size(), p};
    auto shader = [&](std::uint32_t local) {
        return cursor.pos && RetainedSurfaceIds::Bind(ids.shaders, local, init[cursor.pos - 1u].operands[3].u32);
    };
    std::uint32_t args_root = 0u, attenuation_root = 0u, geometry_root = 0u;
    for (const auto& r : rows) {
        auto arguments = r.arguments;
        if (!cursor.InitCompute(prefix+"ArgsCS", args_root,
                {{"draw_table", "srv", 8u, table}, {"arguments", "uav", 0u, arguments}}, 1u, 1u) ||
            !shader(500u + r.id)) return false;
    }
    if (!ids.Root(50u, args_root) ||
        !cursor.InitCompute("RetainedAttenuationCS", attenuation_root, {{"attenuation", "uav", 0u, attenuation}}, 32768u) ||
        !ids.Root(52u, attenuation_root) || !ids.Resource(11u, attenuation) || !shader(600u) ||
        !p.Storage(attenuation, p.InitFamily(), 1u, 131072u)) return false;
    auto vertex = ids.R(12u), index = ids.R(13u);
    auto uploaded=[&](std::uint32_t recipe,std::uint32_t slot) {
        return creations.resources.count(recipe) && uploads.count(recipe) &&
            creations.resources.at(recipe)<uploads.at(recipe) && uploads.at(recipe)<first &&
            p.Storage(recipe,p.InitFamily(),slot) && p.proof.initialization.insert(uploads.at(recipe)).second;
    };
    if (shape.spatial_resource && !uploaded(shape.spatial_resource, kRetainedSpatialSlot)) return false;
    for (auto i = 0u; i < shape.geometry_count; ++i) {
        const auto& geometry = shape.geometries[i];
        auto recipe = geometry.recipe;
        if(geometry.version==3u) {
            std::uint32_t root=0u,work_a=0u,work_b=0u;
            auto stage=[&](std::uint32_t ident,const std::string& entry,std::uint32_t count,
                           std::uint32_t& input,std::uint32_t& output) {
                return cursor.InitCompute(entry,root,{{"vertices","uav",0u,vertex},{"indices","uav",1u,index},
                    {"shell_input","uav",2u,input},{"shell_output","uav",3u,output},
                    {"draw_table","srv",8u,table},{"subdivided_shell_recipe","srv",0u,recipe}},count) && shader(ident);
            };
            if(!stage(610u,prefix+"ShellSeedCS",2u*shape.shell_aliases,work_b,work_a) ||
               !ids.Resource(164u,work_a) || !ids.Resource(165u,work_b))return false;
            auto input=work_a,output=work_b;
            for(auto level=1u;level<=shape.shell_levels;++level) {
                const auto edge=(1u<<level)+1u;
                if(!stage(610u+level,prefix+"ShellStep"+std::to_string(level)+"CS",12u*edge*edge,input,output))return false;
                std::swap(input,output);
            }
            if(!stage(614u,prefix+"ShellEmitCS",geometry.vertices,input,output) || !ids.Root(54u,root) ||
               !p.Storage(work_a,p.InitFamily(),16u,32ull*shape.shell_aliases) ||
               !p.Storage(work_b,p.InitFamily(),17u,32ull*shape.shell_aliases) || !uploaded(recipe,15u))return false;
            continue;
        }
        const auto entry = prefix+(geometry.version == 1u ? "StaticGroupCS" : "DeformedGroupCS");
        if (!cursor.InitCompute(entry, geometry_root, {{"vertices", "uav", 0u, vertex}, {"indices", "uav", 1u, index},
                {"draw_table", "srv", 8u, table}, {"geometry_recipe", "srv", 0u, recipe}}, geometry.vertices) ||
            !shader(601u + i) || !creations.resources.count(recipe) || !uploads.count(recipe) ||
            creations.resources.at(recipe) >= uploads.at(recipe) || uploads.at(recipe) >= first ||
            !p.Storage(recipe, p.InitFamily(), kRetainedGeometryRecipeSlot) ||
            !p.proof.initialization.insert(uploads.at(recipe)).second) return false;
    }
    if (!ids.Root(51u, geometry_root)) return false;
    for (auto i = 0u; i < shape.image_count; ++i) {
        const auto start = cursor.pos;
        const auto& image = shape.images[i];
        if(shape.version==10u && i==shape.dots_ordinal) {
            auto work_a=image.work_a,work_b=image.work_b,resource=image.resource,recipe=shape.dots_resource;
            std::uint32_t root=0u,ordinal=0u;
            auto stage=[&](std::string_view entry,std::uint32_t count,std::uint32_t group=64u) {
                return cursor.InitCompute(entry,root,{{"image_work_a","uav",6u,work_a},{"image_work_b","uav",7u,work_b},
                    {"image","uav",8u,resource},{"ordered_dots_recipe","srv",0u,recipe}},count,group) && shader(700u+32u*i+ordinal++);
            };
            const auto pixels=image.shape.width*image.shape.height;
            if(!stage("RetainedV10DotsClear15CS",pixels) || !stage("RetainedV10DotsScatter15CS",1u,1u) ||
               !stage("RetainedImageStore15CS",pixels))return false;
            for(auto extent=image.shape.width/2u;extent;extent/=2u)
                if(!stage("RetainedImageMip15CS",extent*extent))return false;
            if(!ids.Root(60u+i,root) || !p.Storage(resource,p.InitFamily(),4u,4ull*image.shape.packed_texels) ||
               !p.Storage(work_a,p.InitFamily(),5u,8ull*pixels) || !p.Storage(work_b,p.InitFamily(),6u,8ull*pixels) ||
               !uploaded(recipe,18u))return false;
            continue;
        }
        if (!RetainedImageChain(cursor, image.shape, image.resource) || cursor.pos <= start ||
            (cursor.pos - start) % 5u || (cursor.pos - start) / 5u > 29u ||
            !ids.Root(60u + i, init[start].operands[0].u32) ||
            init[start + 1u].operands[2].u32 != image.work_a || init[start + 2u].operands[2].u32 != image.work_b) return false;
        for (auto j = 0u; j < (cursor.pos - start) / 5u; ++j)
            if (!RetainedSurfaceIds::Bind(ids.shaders, 700u + 32u * i + j, init[start + 5u * j + 4u].operands[3].u32)) return false;
    }
    for (auto i = first; i < cursor.pos; ++i) p.proof.initialization.insert(i);
    p.proof.initialization.insert(uploads.at(table));
    return true;
}

bool RetainedCompositionFrame(const std::vector<Instruction>& frame, RetainedProgram& p,
                              const std::vector<RetainedRow>& rows, const RetainedCompositionShape& shape,
                              RetainedSurfaceIds& ids, std::uint32_t attenuation, std::size_t begin, std::size_t end) {
    using T = RasterType;
    auto clock = 1u, output = 2u, table = shape.table;
    RetainedCursor cursor{frame, begin, end, p};
    if (!cursor.Exact("frame.set_timeline", {{T::U32, 1u}, {T::U64, 0u}}) || !cursor.Barrier(14u, table)) return false;
    const auto casters = static_cast<std::uint32_t>(std::popcount(shape.caster_mask));
    const auto shadow_lights = static_cast<std::uint32_t>(std::popcount(shape.shadow_mask));
    const auto shadow_count = 6u * shadow_lights;
    std::array<std::uint32_t, 24u> depths{};
    std::uint32_t at = 0u;
    const auto& ambient = rows[shadow_count * casters];
    for (auto face = 0u; face < shadow_count; ++face) {
        if (cursor.pos >= end || !RasterSignature(frame[cursor.pos], "frame.set_render_targets", {T::ResourceRef, T::ResourceRef})) return false;
        const auto& args = frame[cursor.pos].operands;
        if (!ids.Resource(22u, args[0].u32) || !ids.Resource(40u + face, args[1].u32)) return false;
        auto target = ambient; target.color = ids.R(22u); target.depth = ids.R(40u + face);
        depths[face] = target.depth;
        if (!p.Storage(target.color, p.SurfaceFamily(), 2u, 1048576u) ||
            !p.Storage(target.depth, p.SurfaceFamily(), 3u, 1048576u) || !cursor.Targets("frame", target)) return false;
        for (auto caster = 0u; caster < casters; ++caster) {
            const auto& row = rows[at++]; auto root = row.root;
            if (!cursor.Root("frame", p.SurfaceFamily(), true, root,
                    {{"time", "cbv", 0u, clock}, {"draw_table", "srv", 8u, table}}) || !cursor.Draw("frame", row)) return false;
        }
    }
    for (auto i = 0u; i < shadow_count; ++i) if (!cursor.Barrier(8u, depths[i])) return false;
    if (!cursor.Targets("frame", ambient, true, (shape.version == 9u || shape.version == 10u) ? &shape : nullptr)) return false;
    std::set<std::uint32_t> sampled;
    for (; at < rows.size(); ++at) {
        const auto& row = rows[at]; auto root = row.root;
        if (row.role == 3u) {
            if (shape.shadow_mask & (1u << (row.light - 1u))) {
                const auto dense = std::popcount(shape.shadow_mask & ((1u << (row.light - 1u)) - 1u));
                auto* faces = depths.data() + 6u * dense;
                if (!cursor.Root("frame", p.SurfaceFamily(), true, root, {{"time", "cbv", 0u, clock}, {"draw_table", "srv", 8u, table},
                    {"attenuation", "srv", 1u, attenuation}, {"shadow0", "srv", 2u, faces[0]}, {"shadow1", "srv", 3u, faces[1]},
                    {"shadow2", "srv", 4u, faces[2]}, {"shadow3", "srv", 5u, faces[3]},
                    {"shadow4", "srv", 6u, faces[4]}, {"shadow5", "srv", 7u, faces[5]}})) return false;
            } else if (!cursor.Root("frame", p.SurfaceFamily(), true, root,
                {{"time", "cbv", 0u, clock}, {"draw_table", "srv", 8u, table}, {"attenuation", "srv", 1u, attenuation}})) return false;
        } else if (row.role == 4u) {
            auto image = row.retained;
            if ((sampled.insert(image).second && !cursor.Barrier(8u, image)) ||
                !cursor.Root("frame", p.SurfaceFamily(), true, root,
                    {{"time", "cbv", 0u, clock}, {"draw_table", "srv", 8u, table}, {"image", "srv", 1u, image}})) return false;
        } else if (!cursor.Root("frame", p.SurfaceFamily(), true, root,
            {{"time", "cbv", 0u, clock}, {"draw_table", "srv", 8u, table}})) return false;
        if (!cursor.Draw("frame", row)) return false;
    }
    std::uint32_t output_root = 0u;
    auto color = ids.R(20u);
    const auto descriptor = p.resources.at(color);
    const auto width = (shape.version == 9u || shape.version == 10u) ? shape.present_width : descriptor->width;
    const auto height = (shape.version == 9u || shape.version == 10u) ? shape.present_height : descriptor->height;
    auto output_entry = "RetainedV"+std::to_string(shape.version)+"OutputCS";
    std::uint32_t color_slot = 0u;
    if (shape.spatial_resource) {
        std::uint32_t color_root = 0u, blur_root = 0u, merge_root = 0u;
        std::uint32_t work_a = 0u, work_b = 0u, bank = shape.spatial_resource;
        const auto family = p.OutputFamily();
        auto dispatch = [&](std::uint32_t id, std::uint32_t root, std::string_view entry,
                            std::uint32_t destination, std::uint32_t w, std::uint32_t h) {
            return cursor.Barrier(4u, destination) &&
                cursor.Dispatch("frame", family, entry, root, (w+7u)/8u, (h+7u)/8u, 8u, 8u) &&
                RetainedSurfaceIds::Bind(ids.shaders, id, frame[cursor.pos-1u].operands[3].u32);
        };
        if (!cursor.Root("frame", family, false, color_root,
                {{"scene", "srv", 0u, color}, {"destination", "uav", 1u, work_a}}) ||
            !dispatch(880u, color_root, "RetainedSpatialColorCS", work_a, shape.storage_width, shape.storage_height)) return false;
        auto input = work_a;
        auto destination = work_b;
        for (auto stage = 0u; stage < shape.spatial_stages; ++stage) {
            if (!cursor.Root("frame", family, false, blur_root,
                    {{"filtered", "srv", 1u, input}, {"retained_spatial_post", "srv", kRetainedSpatialSlot, bank},
                     {"destination", "uav", 1u, destination}}) ||
                destination == input ||
                !dispatch(881u+stage, blur_root, "RetainedSpatialBlurCS", destination, shape.storage_width, shape.storage_height)) return false;
            if (!stage) work_b = destination;
            std::swap(input, destination);
        }
        if (!cursor.Root("frame", family, false, merge_root,
                {{"scene", "srv", 0u, color}, {"filtered", "srv", 1u, input}, {"destination", "uav", 1u, destination}}) ||
            !dispatch(889u, merge_root, "RetainedSpatialMergeCS", destination, shape.active_width, shape.active_height) ||
            !ids.Root(96u, color_root) || !ids.Root(97u, blur_root) || !ids.Root(98u, merge_root) ||
            !ids.Resource(23u, work_a) || !ids.Resource(24u, work_b)) return false;
        for (const auto& [id, name] : {std::pair{work_a, "retained_spatial_a"}, std::pair{work_b, "retained_spatial_b"}}) {
            const auto plane = p.Storage(id, p.SurfaceFamily(), 1u, 4ull * shape.storage_width * shape.storage_height);
            if (!plane || plane->name != name || plane->width != shape.storage_width || plane->height != shape.storage_height) return false;
        }
        color = destination;
        color_slot = 1u;
        output_entry = "RetainedSpatialOutputCS";
    }
    if (!cursor.Root("frame", p.OutputFamily(), false, output_root,
            {{"time", "cbv", 0u, clock}, {"color", "srv", color_slot, color}, {"output", "uav", 0u, output}}) ||
        !ids.Root(99u, output_root) || !cursor.Barrier(4u, output) ||
        !cursor.Dispatch("frame", p.OutputFamily(), output_entry,
                         output_root, (width + 7u) / 8u, (height + 7u) / 8u, 8u, 8u) ||
        !RetainedSurfaceIds::Bind(ids.shaders, 900u, frame[cursor.pos - 1u].operands[3].u32) || cursor.pos != end) return false;
    const auto expected_resources = 6u + (shape.spatial_resource ? 3u : 0u) + (shape.version==10u?3u:0u) + shape.geometry_count + 3u * shape.image_count + shape.draws +
        (shadow_count ? 1u + shadow_count : 0u);
    const auto expected_roots = 5u + (shape.spatial_resource ? 3u : 0u) + (shape.version==10u?1u:0u) + 2u * shape.image_count + shadow_lights +
        (shape.lights > shadow_lights ? 1u : 0u) + (shape.shadow_mask && shape.caster_mask ? 1u : 0u);
    if (p.proof.resources.size() != expected_resources || ids.resources.size() != expected_resources + 3u ||
        p.proof.roots.size() != expected_roots || ids.roots.size() != expected_roots ||
        p.proof.shaders.size() != ids.shaders.size()) return false;
    p.proof.bodies.emplace(begin, end);
    return true;
}
