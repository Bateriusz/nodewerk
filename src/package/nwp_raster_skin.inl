// RPT8 and SKN1 source-free admission. Counts and byte extents are checked
// before indexing any variable-sized section. The edge split and spoke ranks
// follow tools/nw06_indexed_cage.py and the GenMesh attribution in mesh_half_edges.h.
struct RasterSkinCounts {
    std::uint32_t bones, controls, faces, fans, corners;

    bool Valid() const {
        return bones >= 1u && bones <= 128u && controls >= 4u && controls <= 2048u &&
            faces >= 1u && faces <= 4096u/3u && fans >= controls && fans <= 2048u &&
            corners <= 4096u && corners % 2u == 0u &&
            corners >= 3u*faces && corners <= 8u*faces &&
            Vertices() >= 3u && Vertices() <= 4096u;
    }
    std::uint32_t Vertices() const { return faces + fans + corners/2u; }
    std::uint32_t ScratchWords() const { return 24u*bones + 4u*controls + 4u*Vertices(); }
    std::array<std::uint32_t, 9u> Offsets() const {
        const auto v = Vertices();
        std::array<std::uint32_t, 9u> offsets{
            32u, 28u*bones, 5u*controls, faces+1u, 4u*corners, 3u*fans, corners, 3u*v+1u, 8u*corners};
        std::partial_sum(offsets.begin(), offsets.end(), offsets.begin());
        return offsets;
    }
};

struct RasterSkinBank {
    std::uint32_t ordinal, recipe, scratch, root;
    std::array<std::uint32_t, 5u> shaders;
    RasterSkinCounts counts;
};

struct RasterSkinClock {
    std::uint32_t master, duration;
};

std::uint64_t SkinCeil(std::uint64_t numerator, std::uint64_t denominator) {
    return numerator / denominator + (numerator % denominator != 0u);
}

// The bank header fixes one full, exact half-open window. Repeat the
// projection reader's checked products used by the split-integer shader.
bool ReadRasterSkinClock(const std::uint8_t* data, RasterSkinClock& out) {
    constexpr std::uint64_t q = 65536u;
    const auto n = ReadU32(data), d = ReadU32(data+4u), s = ReadU32(data+8u);
    const auto master = ReadU32(data+12u), duration = ReadU32(data+16u);
    const auto lo = ReadU32(data+20u), hi = ReadU32(data+24u);
    if (!n || !d || !s || n > 65535u || d > 65535u || s > 65535u || std::gcd(n,d) != 1u ||
        !duration || hi <= lo) return false;
    const auto first_master = [&](std::uint32_t beat) {
        return SkinCeil(SkinCeil(std::uint64_t(beat)*s,q)*d,n);
    };
    const auto right = std::uint64_t(master)+duration;
    if (right > UINT32_MAX || master != first_master(lo) || right != first_master(hi)) return false;
    const auto last = right-1u, sample = last*n/d, beat = sample*q/s;
    if (last/d*n > UINT32_MAX || std::uint64_t(d-1u)*n > UINT32_MAX || sample > UINT32_MAX ||
        sample/s*q > UINT32_MAX || (s-1u)*q > UINT32_MAX || beat > UINT32_MAX) return false;
    const auto first_beat = (std::uint64_t(master)*n/d)*q/s;
    if (first_beat < lo || first_beat > beat || beat >= hi ||
        (beat-lo)*(q/std::gcd(std::uint64_t(hi-lo),q)) > UINT32_MAX) return false;
    out = {master,duration};
    return true;
}

constexpr std::uint64_t kSkinQ = 65536u;
constexpr std::uint64_t kSkinAffineLimit = 512u*kSkinQ;

bool SkinFloat(std::uint32_t bits, float limit) {
    const auto magnitude = bits & 0x7fffffffu;
    if (magnitude == 0u) return bits == 0u;
    return magnitude >= 0x00800000u && magnitude <= std::bit_cast<std::uint32_t>(limit);
}

// All inputs to this conversion have already passed SkinFloat. Its largest
// admitted magnitude is 256, and the mantissa has exactly 24 bits.
std::uint64_t SkinQ16(std::uint32_t bits, bool round_up = true) {
    if (!bits) return 0u;
    const auto exponent = static_cast<int>((bits >> 23u)&255u)-134;
    const auto mantissa = std::uint64_t((bits&0x7fffffu)|0x800000u);
    if (exponent >= 0) return mantissa << exponent;
    if (exponent < -24) return round_up ? 1u : 0u;
    const auto denominator = 1ull << -exponent;
    return round_up ? SkinCeil(mantissa,denominator) : mantissa/denominator;
}

std::uint64_t SkinNorm(const std::array<std::uint64_t,3u>& lanes) {
    std::uint64_t low = 0u, high = lanes[0]+lanes[1]+lanes[2];
    const auto squares = lanes[0]*lanes[0]+lanes[1]*lanes[1]+lanes[2]*lanes[2];
    while (low < high) {
        const auto middle = low+(high-low)/2u;
        if (middle*middle < squares) low = middle+1u;
        else high = middle;
    }
    return low;
}

// Norm inputs have lanes <=64Q. Before multiplication both affine operands
// are capped at 512Q. The largest later temporary product (including its 101
// guard numerator or all weights) remains below 2^64 under those bounds.
std::uint64_t SkinProduct(std::uint64_t a, std::uint64_t b) {
    return SkinCeil(a*b,kSkinQ);
}

std::uint64_t SkinGuard(std::uint64_t a) {
    return SkinCeil(101u*a,100u)+1u;
}

struct RasterSkinAffine {
    std::uint64_t gain, offset;
    bool Valid() const { return gain <= kSkinAffineLimit && offset <= kSkinAffineLimit; }
};

RasterSkinAffine ComposeSkinAffine(RasterSkinAffine left, RasterSkinAffine right) {
    return {SkinGuard(SkinProduct(left.gain,right.gain)),
            SkinGuard(SkinProduct(left.offset,right.gain)+right.offset)};
}

bool CheckRasterSkinBounds(const ParameterRecord& recipe, const RasterSkinCounts& counts) {
    const auto offsets = counts.Offsets();
    const auto word = [&](std::size_t i) { return ReadU32(recipe.value.data()+4u*i); };
    const auto mesh_scale = word(17u);
    std::array<std::uint64_t,3u> mesh_shift{};
    if (!mesh_scale || mesh_scale > 4u*kSkinQ || word(21u) > 1u) return false;
    for (std::uint32_t lane = 0u; lane < 3u; ++lane) {
        const auto signed_word = std::int64_t(std::bit_cast<std::int32_t>(word(18u+lane)));
        mesh_shift[lane] = static_cast<std::uint64_t>(signed_word < 0 ? -signed_word : signed_word);
        if (mesh_shift[lane] > 64u*kSkinQ) return false;
    }
    const auto mesh_offset = SkinNorm(mesh_shift);
    std::vector<std::uint32_t> depths(counts.bones);
    std::vector<RasterSkinAffine> world(counts.bones), skin(counts.bones);
    for (std::uint32_t bone = 0u; bone < counts.bones; ++bone) {
        const auto base = offsets[0]+28u*bone;
        const auto parent = word(base);
        if (bone == 0u ? parent != UINT32_MAX : parent >= bone) return false;
        if (bone) {
            depths[bone] = depths[parent]+1u;
            if (depths[bone] > 32u) return false;
        }
        std::uint64_t scale = 0u, reciprocal = 0u;
        std::array<std::uint64_t,3u> translation{}, bind_translation{};
        for (std::uint32_t lane = 0u; lane < 3u; ++lane) {
            for (std::uint32_t key = 0u; key < 3u; ++key) {
                const auto row = base+1u+9u*key;
                const auto s = word(row+lane), r = word(row+3u+lane), t = word(row+6u+lane);
                if (s < 0x3f000000u || s > 0x40000000u || !SkinFloat(r,256.f) || !SkinFloat(t,64.f)) return false;
                if (key == 0u) {
                    reciprocal = (std::max)(reciprocal,SkinCeil(kSkinQ*kSkinQ,SkinQ16(s,false)));
                    bind_translation[lane] = SkinQ16(t);
                } else {
                    scale = (std::max)(scale,SkinQ16(s));
                    translation[lane] = (std::max)(translation[lane],SkinQ16(t));
                }
            }
        }
        const RasterSkinAffine local{SkinGuard(scale),SkinGuard(SkinNorm(translation))};
        const auto bind_gain = SkinGuard(reciprocal);
        const RasterSkinAffine inverse{bind_gain,SkinGuard(SkinProduct(bind_gain,SkinNorm(bind_translation)))};
        if (!local.Valid() || !inverse.Valid()) return false;
        world[bone] = parent == UINT32_MAX ? local : ComposeSkinAffine(local,world[parent]);
        if (!world[bone].Valid()) return false;
        skin[bone] = ComposeSkinAffine(inverse,world[bone]);
        if (!skin[bone].Valid()) return false;
    }
    std::uint64_t max_radius = 0u;
    for (std::uint32_t control = 0u; control < counts.controls; ++control) {
        const auto base = offsets[1]+5u*control;
        std::array<std::uint64_t,3u> coords{};
        for (std::uint32_t lane = 0u; lane < 3u; ++lane) {
            const auto value = word(base+lane);
            if (!SkinFloat(value,64.f)) return false;
            coords[lane] = SkinQ16(value);
        }
        const auto radius = SkinNorm(coords);
        auto ids = word(base+3u), weights = word(base+4u);
        std::array<bool,128u> seen{};
        std::uint32_t sum = 0u;
        std::uint64_t weighted = 0u;
        for (; weights & 255u; ids >>= 8u, weights >>= 8u) {
            const auto id = ids&255u, weight = weights&255u;
            if (id >= counts.bones || seen[id]) return false;
            seen[id] = true;
            sum += weight;
            weighted += weight*SkinGuard(SkinProduct(skin[id].gain,radius)+skin[id].offset);
        }
        if (ids || weights || sum != 255u) return false;
        const auto transformed = SkinGuard(SkinProduct(mesh_scale,SkinGuard(SkinCeil(weighted,255u)))+mesh_offset);
        max_radius = (std::max)(max_radius,transformed);
    }
    return SkinGuard(SkinGuard(max_radius)) <= 64u*kSkinQ;
}

struct RasterSkinCorner {
    std::uint32_t control, twin, rank, fan;
    std::uint32_t before, after;
};

bool CheckRasterSkinTopology(const ParameterRecord& recipe, const ParameterRecord& indices,
                             const RasterSkinCounts& counts) {
    const auto offsets = counts.Offsets();
    const auto word = [&](std::size_t i) { return ReadU32(recipe.value.data()+4u*i); };
    const auto face_start = [&](std::uint32_t f) { return word(offsets[2]+f); };
    const auto H = counts.corners, F = counts.faces, A = counts.fans, V = counts.Vertices();
    if (face_start(0u) || face_start(F) != H || indices.value.size() != 24u*H) return false;
    std::vector<RasterSkinCorner> corners(H);
    for (std::uint32_t f = 0u; f < F; ++f) {
        const auto first = face_start(f), end = face_start(f+1u);
        if (end > H || end <= first || end-first < 3u || end-first > 8u) return false;
        for (auto h = first; h < end; ++h) {
            const auto at = offsets[3]+4u*h;
            auto& c = corners[h];
            c = {word(at),word(at+1u),word(at+2u),word(at+3u),h == first ? end-1u : h-1u,h+1u == end ? first : h+1u};
            if (c.control >= counts.controls || c.twin >= H || c.twin == h || c.rank >= H || c.fan >= A) return false;
        }
    }

    // Visit each source face from the corner after the anchor. Pair with the
    // earliest open reverse occurrence, even for equal endpoint identities.
    std::map<std::pair<std::uint32_t,std::uint32_t>,std::deque<std::uint32_t>> opened;
    std::uint32_t rank = 0u;
    for (std::uint32_t face = 0u; face < F; ++face) {
        const auto first = face_start(face);
        auto h = corners[first].after;
        do {
            const auto& c = corners[h];
            const auto next_control = corners[c.after].control;
            auto reverse = opened.find({next_control,c.control});
            if (reverse != opened.end()) {
                const auto twin = reverse->second.front();
                reverse->second.pop_front();
                if (reverse->second.empty()) opened.erase(reverse);
                if (c.twin != twin || corners[twin].twin != h || c.rank != (corners[twin].rank^1u)) return false;
            } else {
                if (c.rank != rank) return false;
                rank += 2u;
                opened[{c.control,next_control}].push_back(h);
            }
            h = c.after;
        } while (h != corners[first].after);
    }
    if (!opened.empty() || rank != H) return false;

    std::vector<bool> visited(H), used_controls(counts.controls);
    std::uint32_t fan = 0u, order = 0u;
    for (std::uint32_t first = 0u; first < H; ++first) {
        if (visited[first]) continue;
        if (fan >= A) return false;
        const auto row = offsets[4]+3u*fan, control = corners[first].control, degree = word(row+2u);
        if (word(row) != control || word(row+1u) != order || degree < 2u || degree > 32u || degree > H-order) return false;
        used_controls[control] = true;
        auto h = first;
        for (std::uint32_t i = 0u; i < degree; ++i) {
            const auto& c = corners[h];
            if (visited[h] || c.control != control || c.fan != fan || word(offsets[5]+order++) != h) return false;
            visited[h] = true;
            h = corners[c.before].twin;
        }
        if (h != first) return false;
        ++fan;
    }
    if (fan != A || order != H || std::find(used_controls.begin(),used_controls.end(),false) != used_controls.end()) return false;
    for (std::uint32_t f = 0u; f < F; ++f) {
        std::set<std::uint32_t> distinct;
        std::uint32_t runs = 0u;
        for (auto h = face_start(f); h < face_start(f+1u); ++h) {
            distinct.insert(corners[h].fan);
            runs += corners[h].fan != corners[corners[h].before].fan;
        }
        if ((std::max)(1u,runs) != distinct.size()) return false;
    }

    std::vector<std::uint32_t> edges(H);
    auto next_vertex = F+A;
    for (std::uint32_t h = 0u; h < H; ++h)
        if (h < corners[h].twin) edges[h] = edges[corners[h].twin] = next_vertex++;

    // Split source edges in rank order, then insert the spokes using the
    // source cut. Derived face IDs and anchors fix the exact IA triangles.
    std::vector<std::uint32_t> vertices(4u*H), refined_ranks(4u*H);
    std::uint32_t next_face = F, next_spoke = 2u*H;
    constexpr std::array<std::uint32_t,6u> triangles{0u,1u,2u,0u,2u,3u};
    for (std::uint32_t f = 0u; f < F; ++f) {
        const auto first = face_start(f), degree = face_start(f+1u)-first;
        auto cut = 0u;
        for (std::uint32_t i = 1u; i < degree; ++i)
            if (corners[first+i].rank/2u > corners[first+cut].rank/2u) cut = i;
        for (std::uint32_t i = 0u; i < degree; ++i) {
            const auto h = first+i;
            const auto& c = corners[h];
            const auto slot = (i+degree-cut-1u)%degree, incoming = corners[c.before].rank;
            const std::array<std::uint32_t,4u> quad{F+c.fan,edges[h],f,edges[c.before]};
            const std::array<std::uint32_t,4u> ranks{
                c.rank + H*(c.rank&1u),
                next_spoke + (slot+1u < degree ? 2u*(slot+1u) : 1u),
                next_spoke + (slot ? 2u*slot+1u : 0u),
                incoming + H*(1u-(incoming&1u))};
            std::copy(quad.begin(),quad.end(),vertices.begin()+4u*h);
            std::copy(ranks.begin(),ranks.end(),refined_ranks.begin()+4u*h);
            const auto face = slot ? next_face+slot-1u : f, anchor = slot+1u == degree ? 3u : 2u;
            for (std::uint32_t j = 0u; j < triangles.size(); ++j) {
                const auto id = quad[(anchor+triangles[j])%4u];
                if (id != ReadU32(indices.value.data()+24u*face+4u*j)) return false;
            }
            if (quad[1] == quad[3] && (anchor&1u)) return false;
        }
        next_face += degree-1u;
        next_spoke += 2u*degree;
    }

    std::vector<std::uint32_t> by_rank(4u*H,UINT32_MAX), normal_start(V,UINT32_MAX), valence(V);
    for (std::uint32_t h = 0u; h < 4u*H; ++h) {
        const auto r = refined_ranks[h], v = vertices[h];
        if (r >= 4u*H || by_rank[r] != UINT32_MAX) return false;
        by_rank[r] = h;
        if (!valence[v]++ || r > refined_ranks[normal_start[v]]) normal_start[v] = h;
    }
    auto contribution = 0u;
    for (std::uint32_t v = 0u; v < V; ++v) {
        const auto row = offsets[6]+3u*v;
        if (!SkinFloat(word(row),32.f) || !SkinFloat(word(row+1u),32.f) || word(row+2u) != contribution ||
            valence[v] < 2u || valence[v] > 32u) return false;
        const auto start = normal_start[v];
        auto h = start;
        for (std::uint32_t i = 0u; i < valence[v]; ++i) {
            if (vertices[h] != v || (i && h == start)) return false;
            const auto base = h&~3u, before = base+(h+3u)%4u, after = base+(h+1u)%4u;
            if (word(offsets[7]+2u*contribution) != vertices[after] ||
                word(offsets[7]+2u*contribution+1u) != vertices[before]) return false;
            ++contribution;
            h = by_rank[refined_ranks[before]^1u];
        }
        if (h != start) return false;
    }
    return contribution == 4u*H && word(offsets[6]+3u*V) == contribution;
}

bool ReadRasterSkinRecipe(const ParameterRecord& recipe, const ParameterRecord& indices,
                          const RasterSkinCounts& counts, RasterSkinClock& clock) {
    const auto offsets = counts.Offsets();
    const auto word = [&](std::size_t i) { return ReadU32(recipe.value.data()+4u*i); };
    // Counts were derived and bounded by the RPT8 directory.
    if (recipe.value.size() != 4u*offsets.back() || offsets.back() > kRasterSkinRecipeBytes/4u ||
        word(0u) != 0x314e4b53u || word(1u) != 1u || word(2u) != recipe.value.size() ||
        word(3u) != counts.bones || word(4u) != counts.controls || word(5u) != counts.faces ||
        word(6u) != counts.fans || word(7u) != counts.corners || word(8u) != counts.Vertices() ||
        word(29u) || word(30u) || word(31u)) return false;
    for (std::uint32_t i = 0u; i < 8u; ++i) if (word(9u+i) != offsets[i]) return false;
    return ReadRasterSkinClock(recipe.value.data()+22u*4u,clock) &&
        CheckRasterSkinBounds(recipe,counts) && CheckRasterSkinTopology(recipe,indices,counts);
}

bool RasterSkinRoot(const RootSignatureRecord& root) {
    if (!RasterRoot(root,kRasterSkinFamily,
        {{"time","cbv",0u},{"skin_recipe","srv",25u},{"skin_scratch","uav",1u},{"skin_vertices","uav",2u}})) return false;
    std::vector<SerializedRootParameter> parameters;
    std::vector<SerializedDescriptorRange> ranges;
    std::vector<Diagnostic> diagnostics;
    std::uint32_t flags = 0u, version = 0u;
    if (!ParseRootSignatureBlob(root.blob,parameters,ranges,diagnostics,&flags,&version) || !diagnostics.empty() ||
        version != 1u || flags || parameters.size() != 4u || ranges.size() != 3u) return false;
    constexpr std::array<std::uint32_t,3u> slots{25u,1u,2u};
    std::array<bool,3u> seen{};
    for (std::size_t i = 0u; i < slots.size(); ++i) {
        const auto& p = parameters[i+1u];
        if (p.type || p.visibility || p.value1 != 1u || p.value0 >= ranges.size() || seen[p.value0]) return false;
        seen[p.value0] = true;
        const auto& r = ranges[p.value0];
        if (r.type != (i ? 1u : 0u) || r.count != 1u || r.base_register != slots[i] || r.space || r.offset) return false;
    }
    return true;
}

constexpr std::size_t kRasterSkinFrameOps = 16u;

bool RasterSkinFrame(const std::vector<Instruction>& frame, std::size_t begin, std::size_t end,
                     const RasterSkinBank& skin, std::uint32_t vertex,
                     const RasterRoots& roots, const RasterShaders& shaders, RasterOwnership& proof,
                     std::set<std::uint32_t>& used_roots, std::set<std::uint32_t>& used_shaders) {
    using T = RasterType;
    if (end-begin < kRasterSkinFrameOps || !roots.count(skin.root) || !RasterSkinRoot(*roots.at(skin.root))) return false;
    auto pos = begin;
    if (!RasterExact(frame[pos++],"frame.set_root_signature",{{T::RootSignatureRef,skin.root}}) ||
        !RasterExact(frame[pos++],"frame.set_root_constants",{{T::U32,0u},{T::ResourceRef,1u},{T::U32,1u}})) return false;
    proof.bindings.insert({skin.root,0u,1u});
    std::uint32_t parameter = 1u;
    for (const auto id : {skin.recipe,skin.scratch,vertex}) {
        if (!RasterExact(frame[pos++],"frame.set_descriptor_table",
                         {{T::U32,parameter},{T::String,0u,"cbv_srv_uav"},{T::ResourceRef,id}})) return false;
        proof.bindings.insert({skin.root,parameter++,id});
    }
    const auto barrier = [&](std::uint32_t id) {
        return RasterExact(frame[pos++],"frame.barrier",{{T::U32,4u},{T::ResourceRef,id}});
    };
    if (!barrier(skin.scratch) || !barrier(vertex)) return false;
    const auto& c = skin.counts;
    const std::array<std::uint32_t,5u> groups{
        1u,(c.controls+63u)/64u,(c.faces+63u)/64u,(c.fans+c.corners/2u+63u)/64u,(c.Vertices()+63u)/64u};
    constexpr std::array<std::string_view,5u> entries{
        "SkinPaletteCS","SkinControlsCS","SkinCentresCS","SkinEdgesEvenCS","SkinNormalsCS"};
    for (std::size_t i = 0u; i < entries.size(); ++i) {
        const auto shader = skin.shaders[i];
        if ((i && !barrier(skin.scratch)) || !shaders.count(shader) ||
            !RasterShader(*shaders.at(shader),kRasterSkinFamily,skin.root,entries[i],"cs_6_0",i ? 64u : 1u,1u,1u) ||
            !RasterExact(frame[pos++],"frame.dispatch",{{T::U32,groups[i]},{T::U32,1u},{T::U32,1u},{T::ShaderRef,shader}}) ||
            !used_shaders.insert(shader).second) return false;
    }
    return used_roots.insert(skin.root).second;
}

bool RasterSkinPlacement(const Package& package, const RasterSkinClock& clock, std::size_t body_begin) {
    if (body_begin) {
        const auto& select = package.frame[body_begin-1u];
        if (!RasterSignature(select,"frame.select_cue",{RasterType::U32,RasterType::U32,RasterType::U32})) return false;
        const auto master = std::uint64_t(select.operands[0].u32);
        const auto end = std::uint64_t(select.operands[1].u32);
        const auto local = std::uint64_t(select.operands[2].u32);
        return end > master && local < clock.duration && local + (end-master) <= clock.duration &&
            master >= local && master-local == clock.master;
    }
    const ParameterRecord* duration = nullptr;
    for (const auto& p : package.parameters) if (p.name == "nw06.timeline.duration_ticks") {
        if (duration) return false;
        duration = &p;
    }
    return duration && duration->type == "uint" && duration->phase == "frame" && duration->component_count == 1u &&
        duration->value.size() == 4u && ReadU32(duration->value.data()) == clock.duration &&
        !duration->timeline_start_frame && !duration->timeline_end_frame && !duration->timeline_step &&
        duration->timeline_interpolation == "none";
}
