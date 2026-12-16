// RGR1 geometry recipe wire validation. Directory offsets point to native NWP
// little-endian bytes. The view borrows the package's immutable parameter data.
enum RetainedRecipeSection : std::size_t {
    RecipeScale, RecipeRotation, RecipeTranslation, RecipeExtra, RecipePrimitive,
    RecipeTessellation, RecipeFace, RecipeCorner, RecipeStep, RecipePlacement,
    RecipeWork, RecipeProducerLanes = 11u, RecipeAssembly = 12u,
    RecipeNormalStart = 11u, RecipeNormalFace, RecipeReceiverFirst, RecipeShape,
    RecipeMotionCenter, RecipeDelay, RecipeRotationRate, RecipeBranch,
    RecipePermutation, RecipeGradients, RecipeRingIndex = 13u, RecipeRing = 14u,
};

constexpr std::array<std::uint32_t, 13> kProducerRecipeStrides{3, 9, 3, 3, 4, 3, 3, 4, 4, 3, 2, 3, 15};
constexpr std::array<std::uint32_t, 21> kReceiverRecipeStrides{3, 9, 3, 3, 4, 3, 3, 4, 4, 3, 2, 1, 1, 1, 2, 3, 4, 3, 46, 1, 3};
constexpr std::array<std::uint32_t, 15> kStaticGroupRecipeStrides{3, 9, 3, 3, 4, 3, 3, 4, 4, 3, 2, 3, 15, 2, 2};
#include "nwp_retained_ring.inl"

struct RetainedRecipe {
    struct Section {
        std::uint32_t count = 0u, stride = 0u;
        const std::uint8_t* data = nullptr;
    };
    std::array<Section, kReceiverRecipeStrides.size()> sections{};
    std::uint32_t table = 0u, role = 0u, ordinal = 0u, resource = 0u;
    bool deformed = false;

    std::uint32_t Count(RetainedRecipeSection section) const { return sections[section].count; }
    std::uint32_t Word(RetainedRecipeSection section, std::uint32_t row, std::uint32_t word = 0u) const {
        const auto& s = sections[section];
        return ReadU32(s.data + 4u * (std::size_t(row) * s.stride + word));
    }
    std::uint32_t FaceBegin(std::uint32_t primitive) const { return Word(RecipePrimitive, primitive, 1u); }
    std::uint32_t FaceEnd(std::uint32_t primitive) const {
        return primitive + 1u < Count(RecipePrimitive) ? FaceBegin(primitive + 1u) : Count(RecipeFace);
    }
};

bool ValidateRetainedStaticGroupRecipe(const RetainedRecipe& recipe);

// Construct this context only after authenticating the typed RDL8 owner header.
// Default/legacy calls keep the original ordinal limits.
struct RetainedRecipeOwnerContext {
    std::uint32_t table = 0u, geometries = 0u;
};

bool ReadRetainedRecipe(const ParameterRecord& parameter, RetainedRecipe& recipe, bool static_group = false,
                        const RetainedRecipeOwnerContext* composition = nullptr) {
    const auto& bytes = parameter.value;
    recipe.deformed = parameter.type == kRetainedDeformedRecipeType;
    if (!IsRetainedGeometryRecipeType(parameter.type) || (recipe.deformed && !static_group) || !parameter.parameter_id ||
        parameter.name != "nw.buffer.init." + std::to_string(parameter.parameter_id) ||
        parameter.phase != "initialization" || parameter.timeline_start_frame || parameter.timeline_end_frame ||
        parameter.timeline_step || parameter.timeline_interpolation != "none" || bytes.size() % 4u ||
        parameter.component_count != bytes.size() / 4u || bytes.size() < 32u || bytes.size() > kMaxBlobBytes) return false;
    auto header = [&](std::size_t index) { return ReadU32(bytes.data() + index * 4u); };
    if (header(0) != (recipe.deformed ? 0x32524752u : 0x31524752u) ||
        header(1) != (recipe.deformed ? 2u : 1u) || !header(4) || header(5) != bytes.size() || header(7)) return false;
    recipe.role = header(2);
    recipe.ordinal = header(3);
    recipe.table = header(4);
    recipe.resource = parameter.parameter_id;
    if (static_group ? recipe.role != 3u : (recipe.role != 1u && recipe.role != 2u)) return false;
    if (composition) {
        if (!static_group || composition->table != recipe.table || !composition->geometries ||
            composition->geometries > 4u || recipe.ordinal >= composition->geometries) return false;
    } else if (recipe.ordinal > (recipe.role == 2u ? 0u : 1u)) return false;
    const auto count = static_group ? kStaticGroupRecipeStrides.size() :
        recipe.role == 1u ? kProducerRecipeStrides.size() : kReceiverRecipeStrides.size();
    std::size_t cursor = 32u + 8u * count;
    if (header(6) != count || cursor > bytes.size()) return false;
    for (std::size_t i = 0; i < count; ++i) {
        const auto offset = header(8u + 2u * i), rows = header(9u + 2u * i);
        const auto stride = static_group ? kStaticGroupRecipeStrides[i] :
            recipe.role == 1u ? kProducerRecipeStrides[i] : kReceiverRecipeStrides[i];
        if (offset != cursor || rows > (bytes.size() - cursor) / (4u * stride)) return false;
        recipe.sections[i] = {rows, stride, bytes.data() + cursor};
        cursor += std::size_t(rows) * 4u * stride;
    }
    return cursor == bytes.size() && (!static_group || ValidateRetainedStaticGroupRecipe(recipe));
}

bool RetainedRecipeFloat(std::uint32_t bits, float low, float high) {
    const auto value = std::bit_cast<float>(bits);
    const auto magnitude = bits & 0x7fffffffu;
    return (magnitude == 0u || magnitude >= 0x00800000u) && value >= low && value <= high;
}

bool RetainedRecipeValues(const RetainedRecipe& recipe, RetainedRecipeSection section, std::uint32_t row,
                          std::uint32_t first, std::uint32_t count, float low, float high) {
    for (std::uint32_t i = first; i < first + count; ++i)
        if (!RetainedRecipeFloat(recipe.Word(section, row, i), low, high)) return false;
    return true;
}

bool RetainedRecipeScaleValue(std::uint32_t bits) {
    return RetainedRecipeFloat(bits, -4096.0f, 4096.0f) && (bits & 0x7fffffffu) >= 0x37800000u;
}

bool RetainedRecipeSrt(const RetainedRecipe& recipe, RetainedRecipeSection section, std::uint32_t row, std::uint32_t first) {
    for (std::uint32_t i = first; i < first + 3u; ++i)
        if (!RetainedRecipeScaleValue(recipe.Word(section, row, i))) return false;
    return RetainedRecipeValues(recipe, section, row, first + 3u, 9u, -1.0f, 1.0f) &&
        RetainedRecipeValues(recipe, section, row, first + 12u, 3u, -4096.0f, 4096.0f);
}

using RetainedCornerKey = std::array<std::uint32_t, 4>;

RetainedCornerKey RetainedRecipeCorner(const RetainedRecipe& recipe, std::uint32_t face, std::uint32_t corner) {
    const auto row = recipe.Word(RecipeFace, face) + corner;
    return {recipe.Word(RecipeCorner, row), recipe.Word(RecipeCorner, row, 1u),
            recipe.Word(RecipeCorner, row, 2u), recipe.Word(RecipeCorner, row, 3u)};
}

bool RetainedRecipeFaceCorners(const RetainedRecipe& recipe, std::uint32_t face, std::uint32_t ordinal,
                               std::uint32_t kind, const std::array<std::uint32_t, 3>& tessellation) {
    std::array<RetainedCornerKey, 4> keys{};
    for (std::uint32_t i = 0; i < keys.size(); ++i) keys[i] = RetainedRecipeCorner(recipe, face, i);
    if (kind == 2u) {
        const auto i = ordinal % 8u, next = (i + 1u) % 8u;
        if (ordinal < 8u) return keys == std::array<RetainedCornerKey, 4>{
            {{i, 1u, 0u, 0u}, {i, 0u, 0u, 0u}, {next, 0u, 0u, 0u}, {next, 1u, 0u, 0u}}};
        const auto top = ordinal < 16u;
        const std::uint32_t y = top ? 1u : 0u, side = top ? 1u : 2u;
        const RetainedCornerKey center{0u, y, 1u, side};
        return keys == std::array<RetainedCornerKey, 4>{
            {center, {top ? next : i, y, 0u, side}, {top ? i : next, y, 0u, side}, center}};
    }
    const auto side = keys[0][3];
    if (side >= (kind == 0u ? 6u : 2u)) return false;
    const auto axis = kind == 0u ? side / 2u : 1u;
    const auto plane = kind == 0u && (side & 1u) ? tessellation[axis] : 0u;
    for (auto it = keys.begin(); it != keys.end(); ++it) {
        const auto& key = *it;
        if (key[3] != side || key[axis] != plane || std::find(keys.begin(), it, key) != it) return false;
        for (std::size_t j = 0; j < tessellation.size(); ++j) {
            const auto limit = kind == 1u && j == 2u ? tessellation[1] : tessellation[j];
            if (key[j] > limit) return false;
        }
    }
    return true;
}

std::array<RetainedCornerKey, 4> RetainedStaticCylinderCorners(std::uint32_t sides, std::uint32_t face) {
    const auto i = face % sides, next = (i + 1u) % sides;
    if (face < sides) return {{{next, 1u, 0u, 0u}, {next, 0u, 0u, 0u}, {i, 0u, 0u, 0u}, {i, 1u, 0u, 0u}}};
    const bool top = face < 2u * sides;
    const std::uint32_t y = top ? 1u : 0u, cap = top ? 1u : 2u;
    const RetainedCornerKey center{0u, y, 1u, cap};
    return {{center, {top ? next : i, y, 0u, cap}, {top ? i : next, y, 0u, cap}, center}};
}

bool RetainedStaticBoxCell(const RetainedRecipe& recipe, std::uint32_t face,
                           const std::array<std::uint32_t, 3>& tessellation,
                           std::set<std::array<std::uint32_t, 3>>& cells) {
    if (!RetainedRecipeFaceCorners(recipe, face, 0u, 0u, tessellation)) return false;
    const auto side = RetainedRecipeCorner(recipe, face, 0u)[3];
    const auto u = (side / 2u + 1u) % 3u, v = (side / 2u + 2u) % 3u;
    std::array<int, 4> x{}, y{};
    for (std::uint32_t i = 0u; i < 4u; ++i) {
        const auto key = RetainedRecipeCorner(recipe, face, i);
        x[i] = static_cast<int>(key[u]);
        y[i] = static_cast<int>(key[v]);
    }
    for (std::size_t i = 0; i < x.size(); ++i) {
        const auto j = (i + 1u) % x.size();
        if (std::abs(x[j] - x[i]) + std::abs(y[j] - y[i]) != 1) return false;
    }
    const auto cross = (x[1] - x[0]) * (y[2] - y[0]) - (y[1] - y[0]) * (x[2] - x[0]);
    return cross == ((side & 1u) != 0u ? 1 : -1) &&
        cells.insert({side, static_cast<std::uint32_t>(*std::min_element(x.begin(), x.end())),
                      static_cast<std::uint32_t>(*std::min_element(y.begin(), y.end()))}).second;
}

bool RetainedStaticGroupFaces(const RetainedRecipe& recipe, std::vector<std::uint8_t>& srt_use) {
    std::uint32_t first = 0u, ring = 0u;
    for (std::uint32_t i = 0u; i < recipe.Count(RecipePrimitive); ++i) {
        const auto srt = recipe.Word(RecipePrimitive, i, 3u);
        if (srt >= srt_use.size() || recipe.FaceBegin(i) != first) return false;
        srt_use[srt] |= 1u;
        const auto kind = recipe.Word(RecipePrimitive, i), flags = recipe.Word(RecipePrimitive, i, 2u);
        const std::array tessellation{recipe.Word(RecipeTessellation, i), recipe.Word(RecipeTessellation, i, 1u),
                                     recipe.Word(RecipeTessellation, i, 2u)};
        const auto [x, y, z] = tessellation;
        if (kind == 0u) {
            if (flags > 15u || std::any_of(tessellation.begin(), tessellation.end(),
                                          [](auto n) { return n < 1u || n > 32u; })) return false;
        } else if (kind != 3u || (flags != 0u && flags != 2u) || x < 3u || x > 32u || y != 1u || z != 1u) {
            return false;
        }
        const auto ring_count = kind == 3u ? x : 0u;
        if (recipe.Word(RecipeRingIndex, i) != ring || recipe.Word(RecipeRingIndex, i, 1u) != ring_count ||
            ring_count > recipe.Count(RecipeRing) - ring) return false;
        if (ring_count != 0u) {
            const auto ring_first = x * (x - 1u) / 2u - 3u;
            for (std::uint32_t j = 0u; j < ring_count; ++j) {
                const auto& expected = kRetainedCylinderRingWords[ring_first + j];
                if (recipe.Word(RecipeRing, ring + j) != expected[0] ||
                    recipe.Word(RecipeRing, ring + j, 1u) != expected[1]) return false;
            }
        }
        ring += ring_count;
        const auto face_count = kind == 3u ? 3u * x : 2u * (x * y + x * z + y * z);
        if (face_count > recipe.Count(RecipeFace) - first) return false;
        std::set<std::array<std::uint32_t, 3>> cells;
        for (std::uint32_t ordinal = 0u; ordinal < face_count; ++ordinal) {
            const auto face = first + ordinal;
            const auto lanes = kind == 3u && ordinal >= x ? 3u : 4u;
            if (recipe.Word(RecipeFace, face) != 4u * face ||
                recipe.Word(RecipeFace, face, 1u) != lanes || recipe.Word(RecipeFace, face, 2u) != ordinal) return false;
            if (kind == 0u) {
                if (!RetainedStaticBoxCell(recipe, face, tessellation, cells)) return false;
            } else {
                const auto expected = RetainedStaticCylinderCorners(x, ordinal);
                for (std::uint32_t corner = 0u; corner < 4u; ++corner)
                    if (RetainedRecipeCorner(recipe, face, corner) != expected[corner]) return false;
            }
        }
        first += face_count;
    }
    return first == recipe.Count(RecipeFace) && ring == recipe.Count(RecipeRing);
}

bool RetainedStaticGroupPlacements(const RetainedRecipe& recipe, std::vector<std::uint8_t>& srt_use) {
    std::vector<bool> live(recipe.Count(RecipePrimitive));
    std::uint32_t step = 0u, triangle = 0u, extra = 1u;
    for (std::uint32_t i = 0u; i < recipe.Count(RecipePlacement); ++i) {
        const auto primitive = recipe.Word(RecipePlacement, i), count = recipe.Word(RecipePlacement, i, 2u);
        if (primitive >= live.size() || recipe.Word(RecipePlacement, i, 1u) != step ||
            count > (recipe.deformed ? 12u : 48u) || count > recipe.Count(RecipeStep) - step) return false;
        live[primitive] = true;
        bool nonlinear = false;
        for (const auto end = step + count; step < end; ++step) {
            const auto op = recipe.Word(RecipeStep, step), a = recipe.Word(RecipeStep, step, 1u);
            const auto b = recipe.Word(RecipeStep, step, 2u), c = recipe.Word(RecipeStep, step, 3u);
            if (recipe.deformed && (op == 6u || op == 7u)) {
                if (nonlinear) return false;
                nonlinear = true;
                if (op == 6u) {
                    if (a >= srt_use.size() || b >= srt_use.size() || c != extra || c >= recipe.Count(RecipeExtra) ||
                        !RetainedRecipeValues(recipe, RecipeExtra, c, 0u, 3u, -128.0f, 128.0f) ||
                        recipe.Word(RecipeExtra, c, 2u)) return false;
                    srt_use[a] |= 1u;
                    srt_use[b] |= 1u;
                    ++extra;
                } else {
                    if (a != extra || b != extra+1u || b >= recipe.Count(RecipeExtra) || c ||
                        !RetainedRecipeValues(recipe, RecipeExtra, a, 0u, 3u, 0.25f, 8.0f) ||
                        !RetainedRecipeValues(recipe, RecipeExtra, b, 0u, 3u, -0x1p-6f, 0x1p-6f)) return false;
                    extra += 2u;
                }
            } else {
                if ((op != 0u && op != 1u && op != 5u) || (op == 5u && nonlinear) || a || c || b >= srt_use.size()) return false;
                srt_use[b] |= op == 0u ? 1u : 2u;
            }
        }
        for (auto face = recipe.FaceBegin(primitive); face < recipe.FaceEnd(primitive); ++face) {
            for (std::uint32_t corner = 2u; corner < recipe.Word(RecipeFace, face, 1u); ++corner) {
                if (triangle >= recipe.Count(RecipeWork) || recipe.Word(RecipeWork, triangle) != i ||
                    recipe.Word(RecipeWork, triangle, 1u) != face || recipe.Word(RecipeProducerLanes, triangle) ||
                    recipe.Word(RecipeProducerLanes, triangle, 1u) != corner - 1u ||
                    recipe.Word(RecipeProducerLanes, triangle, 2u) != corner) return false;
                ++triangle;
            }
        }
    }
    if (triangle != recipe.Count(RecipeWork) || extra != recipe.Count(RecipeExtra) ||
        std::find(live.begin(), live.end(), false) != live.end()) return false;
    return step != 0u ? step == recipe.Count(RecipeStep) :
        recipe.Count(RecipeStep) == 1u && recipe.Word(RecipeStep, 0u) == 3u &&
        !recipe.Word(RecipeStep, 0u, 1u) && !recipe.Word(RecipeStep, 0u, 2u) && !recipe.Word(RecipeStep, 0u, 3u);
}

bool RetainedStaticGroupRotation(const RetainedRecipe& recipe, RetainedRecipeSection section,
                                 std::uint32_t row, std::uint32_t first) {
    if (!RetainedRecipeValues(recipe, section, row, first, 9u, -1.0f, 1.0f)) return false;
    // Each unit row is rounded once to binary32 (norm error <= 2^-24).
    // Check orthogonality and right-handedness with binary64 products.
    std::array<std::array<double, 3>, 3> rows{};
    constexpr double tolerance = 0x1p-22;
    for (std::uint32_t i = 0u; i < 3u; ++i) {
        auto& left = rows[i];
        for (std::uint32_t j = 0u; j < 3u; ++j) {
            const auto bits = recipe.Word(section, row, first + 3u * i + j);
            if (bits == 0x80000000u) return false;
            left[j] = std::bit_cast<float>(bits);
        }
        for (std::uint32_t j = 0u; j <= i; ++j) {
            const auto& right = rows[j];
            const auto dot = (left[0]*right[0] + left[1]*right[1]) + left[2]*right[2];
            if (std::abs(dot - (i == j ? 1.0 : 0.0)) > tolerance) return false;
        }
    }
    for (std::uint32_t i = 0u; i < 3u; ++i) {
        const auto j = (i + 1u) % 3u, k = (i + 2u) % 3u;
        if (std::abs(rows[0][j]*rows[1][k] - rows[0][k]*rows[1][j] - rows[2][i]) > tolerance)
            return false;
    }
    return true;
}

// Stream the already validated role-3 topology in the kernel's operation
// order. A bounded scale or translation can still collapse a triangle, and
// a later transform can hide a nonfinite intermediate.
struct RetainedStaticGeometry {
    using V = std::array<float, 3>;
    struct Srt { V scale; std::array<V, 3> rotation; V translation; };
    struct Lane { V p, n, uv; };
    const RetainedRecipe& recipe;
    bool finite = true;

    float Stage(float x) {
        // Force a rounded binary32 value before any following arithmetic.
        volatile float rounded = x;
        const auto bits = std::bit_cast<std::uint32_t>(static_cast<float>(rounded));
        const auto exponent = bits & 0x7f800000u;
        if (exponent == 0x7f800000u) {
            finite = false;
            return 0.0f;
        }
        return std::bit_cast<float>(exponent ? bits : bits & 0x80000000u);
    }
    V Load(RetainedRecipeSection section, std::uint32_t row, std::uint32_t start) const {
        V v{};
        for (std::uint32_t i = 0u; i < 3u; ++i)
            v[i] = std::bit_cast<float>(recipe.Word(section, row, start + i));
        return v;
    }
    Srt Transform(std::uint32_t row, bool assembly = false) const {
        const auto matrix = assembly ? RecipeAssembly : RecipeRotation;
        const auto start = assembly ? 3u : 0u;
        return {Load(assembly ? RecipeAssembly : RecipeScale, row, 0u),
                {Load(matrix, row, start), Load(matrix, row, start + 3u), Load(matrix, row, start + 6u)},
                Load(assembly ? RecipeAssembly : RecipeTranslation, row, assembly ? 12u : 0u)};
    }
    V Apply(V v, const Srt& s, bool normal = false) {
        V out{};
        for (std::size_t i = 0; i < 3; ++i)
            v[i] = Stage(normal ? v[i] / s.scale[i] : v[i] * s.scale[i]);
        for (std::size_t i = 0; i < 3; ++i) {
            const auto x = Stage(v[0] * s.rotation[0][i]);
            const auto y = Stage(v[1] * s.rotation[1][i]);
            const auto z = Stage(v[2] * s.rotation[2][i]);
            const auto rotated = Stage(Stage(x + y) + z);
            out[i] = normal ? rotated : Stage(rotated + s.translation[i]);
        }
        return out;
    }
    V Cross(const V& origin, V a, V b) {
        V cross{};
        for (std::size_t i = 0; i < 3; ++i) {
            a[i] = Stage(a[i] - origin[i]);
            b[i] = Stage(b[i] - origin[i]);
        }
        for (std::size_t i = 0; i < 3; ++i) {
            const auto j = (i + 1) % 3, k = (i + 2) % 3;
            const float left = Stage(a[j] * b[k]), right = Stage(a[k] * b[j]);
            cross[i] = Stage(left - right);
        }
        return cross;
    }
    bool Nondegenerate(const V& v) {
        const float x = Stage(v[0] * v[0]), y = Stage(v[1] * v[1]), z = Stage(v[2] * v[2]);
        return Stage(Stage(x + y) + z) > 1e-20f && finite;
    }
    Lane Basis(std::uint32_t proto, std::uint32_t face, std::uint32_t lane, const Srt& s) {
        const auto key = RetainedRecipeCorner(recipe, face, lane);
        const auto flags = recipe.Word(RecipePrimitive, proto, 2u);
        if (recipe.Word(RecipePrimitive, proto)) {
            const auto index = recipe.Word(RecipeRingIndex, proto) + key[0];
            const float x = key[2] ? 0.0f : std::bit_cast<float>(recipe.Word(RecipeRing, index));
            const float z = key[2] ? 0.0f : std::bit_cast<float>(recipe.Word(RecipeRing, index, 1u));
            const float top = static_cast<float>(key[1]), sign = key[1] ? 1.0f : -1.0f;
            const V p{x, top - ((flags & 2u) ? 0.0f : 0.5f), z};
            if (key[3]) return {p, {0, sign, 0}, {Stage(x + 0.5f), Stage(0.5f - sign*z), 0}};
            const auto u = static_cast<float>(recipe.Word(RecipeFace, face, 2u) + (lane < 2u ? 1u : 0u));
            return {p, {2*x, 0, 2*z}, {Stage(u / static_cast<float>(recipe.Word(RecipeTessellation, proto))), 1-top, 0}};
        }
        Lane out{};
        for (std::uint32_t i = 0u; i < 3u; ++i) {
            const auto divisions = static_cast<float>(recipe.Word(RecipeTessellation, proto, i));
            out.p[i] = Stage(Stage(static_cast<float>(key[i]) / divisions) - 0.5f);
        }
        const auto side = key[3], axis = side / 2u;
        const auto sign = (side & 1u) ? 1.0f : -1.0f;
        out.n[axis] = sign;
        const V scale = (flags & 8u) ? s.scale : V{1, 1, 1};
        auto component = [&](std::size_t i, float direction) {
            const auto term = Stage(direction * out.p[i] * scale[i]);
            return Stage(term + Stage(scale[i] * 0.5f));
        };
        if (axis == 0u) out.uv = {component(2, sign), component(1, -1), 0};
        if (axis == 1u) out.uv = {component(0, 1), component(2, -sign), 0};
        if (axis == 2u) out.uv = {component(0, -sign), component(1, -1), 0};
        if (flags & 2u) {
            if (side == 4u) out.uv[0] = Stage(out.uv[0] + scale[2]);
            if (side == 1u) out.uv[0] = Stage(out.uv[0] + Stage(scale[2] + scale[0]));
            if (side == 5u) out.uv[0] = Stage(out.uv[0] + Stage(2*scale[2] + scale[0]));
        }
        if (flags & 4u) out.p[1] = Stage(out.p[1] + 0.5f);
        return out;
    }
    bool Check() {
        const auto assembly = Transform(0u, true);
        for (std::uint32_t i = 0u; i < recipe.Count(RecipePlacement); ++i) {
            const auto proto = recipe.Word(RecipePlacement, i);
            const auto first = recipe.Word(RecipePlacement, i, 1u), count = recipe.Word(RecipePlacement, i, 2u);
            const auto prototype = Transform(recipe.Word(RecipePrimitive, proto, 3u));
            for (auto face = recipe.FaceBegin(proto); face < recipe.FaceEnd(proto); ++face) {
                const auto lanes = recipe.Word(RecipeFace, face, 1u);
                std::array<Lane, 4> group{};
                for (std::uint32_t k = 0u; k < lanes; ++k) group[k] = Basis(proto, face, k, prototype);
                auto position = [&](const Srt& s) {
                    for (std::uint32_t k = 0u; k < lanes; ++k) {
                        group[k].p = Apply(group[k].p, s);
                        group[k].n = Apply(group[k].n, s, true);
                    }
                };
                position(prototype);
                for (auto step = first; step < first + count; ++step) {
                    const auto op = recipe.Word(RecipeStep, step);
                    const auto s = Transform(recipe.Word(RecipeStep, step, 2u));
                    if (op == 0u) position(s);
                    else if (op == 1u) {
                        for (std::uint32_t k = 0u; k < lanes; ++k) group[k].uv = Apply(group[k].uv, s);
                    } else {
                        const auto c = Cross(group[0].p, group[1].p, group[2].p);
                        std::size_t axis = 0;
                        for (std::size_t j = 1; j < 3; ++j)
                            if (std::abs(c[j]) > std::abs(c[axis])) axis = j;
                        const float sign = c[axis] > 0.0f ? 1.0f : -1.0f;
                        for (std::uint32_t k = 0u; k < lanes; ++k) {
                            const auto [x, y, z] = Apply(group[k].p, s);
                            group[k].uv = axis == 0 ? V{sign*z, -y, 0} :
                                          axis == 1 ? V{x, -sign*z, 0} : V{-sign*x, -y, 0};
                        }
                    }
                    if (!finite) return false;
                }
                position(assembly);
                for (std::uint32_t k = 0u; k < lanes; ++k) {
                    for (const float x : group[k].p) if (std::abs(x) > 128.0f) return false;
                    for (const float x : group[k].uv) if (std::abs(x) > 4096.0f) return false;
                    if (!Nondegenerate(group[k].n)) return false;
                    if (k >= 2u && !Nondegenerate(Cross(group[0].p, group[k-1u].p, group[k].p))) return false;
                }
            }
        }
        return finite;
    }
};

std::array<std::uint32_t, 256> RetainedRecipePermutation();
constexpr float kRetainedRecipeGradients[16][3]{
    {1,1,0}, {-1,1,0}, {1,-1,0}, {-1,-1,0}, {1,0,1}, {-1,0,1}, {1,0,-1}, {-1,0,-1},
    {0,1,1}, {0,-1,1}, {0,1,-1}, {0,-1,-1}, {1,1,0}, {-1,1,0}, {0,-1,1}, {0,-1,-1}};

#include "nwp_retained_deformed_geometry.inl"

bool ValidateRetainedStaticGroupRecipe(const RetainedRecipe& recipe) {
    const auto primitives = recipe.Count(RecipePrimitive), placements = recipe.Count(RecipePlacement);
    const auto srts = recipe.Count(RecipeScale), work = recipe.Count(RecipeWork), faces = recipe.Count(RecipeFace);
    if (!primitives || primitives > 64u || !placements || placements > std::min(work, 2048u) || work > 16384u ||
        !srts || srts > primitives + 48u * placements || srts != recipe.Count(RecipeRotation) ||
        srts != recipe.Count(RecipeTranslation) || primitives != recipe.Count(RecipeTessellation) ||
        primitives != recipe.Count(RecipeRingIndex) || !faces || faces > work || recipe.Count(RecipeCorner) != 4u * faces ||
        recipe.Count(RecipeProducerLanes) != work || recipe.Count(RecipeAssembly) != 1u || !recipe.Count(RecipeExtra) ||
        recipe.Count(RecipeExtra) > (recipe.deformed ? 1u + 2u*placements : 1u) ||
        recipe.Word(RecipeExtra, 0u) || recipe.Word(RecipeExtra, 0u, 1u) || recipe.Word(RecipeExtra, 0u, 2u)) return false;
    std::vector<std::uint8_t> srt_use(srts);
    if (!RetainedStaticGroupFaces(recipe, srt_use) || !RetainedStaticGroupPlacements(recipe, srt_use)) return false;
    if (recipe.deformed) for (std::uint32_t i = 0; i < primitives; ++i) {
        if (recipe.Word(RecipePrimitive, i) || !(recipe.Word(RecipePrimitive, i, 2u) & 1u)) return false;
    }
    for (std::uint32_t i = 0u; i < srts; ++i) {
        const auto minimum = (srt_use[i] & 1u) != 0u ? 0x1p-16f : -4096.0f;
        if (!srt_use[i] || !RetainedRecipeValues(recipe, RecipeScale, i, 0u, 3u, minimum, 4096.0f) ||
            !RetainedStaticGroupRotation(recipe, RecipeRotation, i, 0u) ||
            !RetainedRecipeValues(recipe, RecipeTranslation, i, 0u, 3u, -4096.0f, 4096.0f)) return false;
    }
    return RetainedRecipeValues(recipe, RecipeAssembly, 0u, 0u, 3u, 0x1p-16f, 4096.0f) &&
        RetainedStaticGroupRotation(recipe, RecipeAssembly, 0u, 3u) &&
        RetainedRecipeValues(recipe, RecipeAssembly, 0u, 12u, 3u, -4096.0f, 4096.0f) &&
        (recipe.deformed ? RetainedDeformedGeometry{{recipe}}.Check() : RetainedStaticGeometry{recipe}.Check());
}

bool RetainedRecipePrimitives(const RetainedRecipe& recipe, std::vector<bool>& used_srts) {
    if (recipe.FaceBegin(0u) != 0u || recipe.Count(RecipeCorner) != 4u * recipe.Count(RecipeFace)) return false;
    for (std::uint32_t i = 0; i < recipe.Count(RecipePrimitive); ++i) {
        const auto kind = recipe.Word(RecipePrimitive, i), flags = recipe.Word(RecipePrimitive, i, 2u);
        const auto srt = recipe.Word(RecipePrimitive, i, 3u);
        if (kind > (recipe.role == 1u ? 2u : 1u) || srt >= used_srts.size()) return false;
        used_srts[srt] = true;
        const std::array tessellation{recipe.Word(RecipeTessellation, i), recipe.Word(RecipeTessellation, i, 1u),
                                     recipe.Word(RecipeTessellation, i, 2u)};
        const auto [x, y, z] = tessellation;
        if (std::any_of(tessellation.begin(), tessellation.end(), [](auto n) { return !n || n > 32u; }) ||
            (kind == 0u && flags > 15u) || (kind == 1u && (flags > 3u || z != 1u)) ||
            (kind == 2u && (flags || x != 8u || y != 1u || z != 1u))) return false;
        const auto possible_faces = kind == 0u ? 2u * (x * y + x * z + y * z) : kind == 1u ? 2u * x * y : 24u;
        const auto first = recipe.FaceBegin(i), end = recipe.FaceEnd(i);
        if (first > end || end > recipe.Count(RecipeFace) || (recipe.role == 1u && first == end)) return false;
        std::uint32_t previous = 0u;
        for (auto face = first; face < end; ++face) {
            const auto ordinal = recipe.Word(RecipeFace, face, 2u);
            const auto corners = kind == 2u && ordinal >= 8u ? 3u : 4u;
            if (ordinal >= possible_faces || (face != first && ordinal <= previous) ||
                recipe.Word(RecipeFace, face) != 4u * face || recipe.Word(RecipeFace, face, 1u) != corners ||
                !RetainedRecipeFaceCorners(recipe, face, ordinal, kind, tessellation)) return false;
            previous = ordinal;
        }
    }
    return true;
}

bool RetainedRecipePlacements(const RetainedRecipe& recipe, std::vector<bool>& used_srts) {
    std::vector<bool> used_primitives(recipe.Count(RecipePrimitive));
    std::uint32_t steps = 0u, extras = 0u;
    for (std::uint32_t i = 0; i < recipe.Count(RecipePlacement); ++i) {
        const auto primitive = recipe.Word(RecipePlacement, i);
        const auto count = recipe.Word(RecipePlacement, i, 2u);
        if (primitive >= used_primitives.size() || (recipe.role == 2u && primitive != i) ||
            recipe.Word(RecipePlacement, i, 1u) != steps || count > 48u || count > recipe.Count(RecipeStep) - steps) return false;
        used_primitives[primitive] = true;
        steps += count;
    }
    if (std::find(used_primitives.begin(), used_primitives.end(), false) != used_primitives.end()) return false;
    if (steps ? recipe.Count(RecipeStep) != steps : recipe.Count(RecipeStep) != 1u || recipe.Word(RecipeStep, 0u) != 3u ||
        recipe.Word(RecipeStep, 0u, 1u) || recipe.Word(RecipeStep, 0u, 2u) || recipe.Word(RecipeStep, 0u, 3u)) return false;
    auto claim_srt = [&](std::uint32_t srt) {
        if (srt >= used_srts.size()) return false;
        used_srts[srt] = true;
        return true;
    };
    for (std::uint32_t i = 0; i < steps; ++i) {
        const auto op = recipe.Word(RecipeStep, i), a = recipe.Word(RecipeStep, i, 1u);
        const auto b = recipe.Word(RecipeStep, i, 2u), c = recipe.Word(RecipeStep, i, 3u);
        switch (op) {
        case 0u:
        case 1u:
            if (a > 255u || !claim_srt(b) || c) return false;
            break;
        case 2u:
            if (!a || a > 128u || (a & (a - 1u)) || b != extras || c != extras + 1u || c >= recipe.Count(RecipeExtra) ||
                !RetainedRecipeValues(recipe, RecipeExtra, b, 0u, 3u, -128.0f, 128.0f) ||
                !RetainedRecipeValues(recipe, RecipeExtra, c, 0u, 3u, 0x1p-16f, 256.0f)) return false;
            extras += 2u;
            break;
        case 3u:
            if (!a || a > 255u || b || c) return false;
            break;
        case 4u:
            if (a || b || c) return false;
            break;
        case 5u:
            if (a || !claim_srt(b) || c) return false;
            break;
        case 6u:
            if (!claim_srt(a) || !claim_srt(b) || c != extras || c >= recipe.Count(RecipeExtra) ||
                !RetainedRecipeValues(recipe, RecipeExtra, c, 0u, 2u, -128.0f, 128.0f) ||
                recipe.Word(RecipeExtra, c, 2u) ||
                double(std::bit_cast<float>(recipe.Word(RecipeExtra, c, 1u))) -
                    std::bit_cast<float>(recipe.Word(RecipeExtra, c)) < 0x1p-16) return false;
            ++extras;
            break;
        default:
            return false;
        }
    }
    if (extras) return recipe.Count(RecipeExtra) == extras;
    return recipe.Count(RecipeExtra) == 1u && !recipe.Word(RecipeExtra, 0u) &&
        !recipe.Word(RecipeExtra, 0u, 1u) && !recipe.Word(RecipeExtra, 0u, 2u);
}

bool RetainedRecipeCommon(const RetainedRecipe& recipe, std::uint32_t work) {
    const bool producer = recipe.role == 1u;
    const auto srt_count = recipe.Count(RecipeScale), primitive_count = recipe.Count(RecipePrimitive);
    const auto placement_count = recipe.Count(RecipePlacement);
    if (!work || recipe.Count(RecipeWork) != work || !primitive_count || primitive_count > (producer ? 64u : 8u) ||
        !placement_count || placement_count > (producer ? std::min(work, 2048u) : 8u) || recipe.Count(RecipeFace) > work ||
        recipe.Count(RecipeTessellation) != primitive_count || (!producer && placement_count != primitive_count) ||
        !srt_count || srt_count > primitive_count + 96u * placement_count || srt_count != recipe.Count(RecipeRotation) ||
        srt_count != recipe.Count(RecipeTranslation)) return false;
    for (std::uint32_t i = 0; i < srt_count; ++i) {
        for (std::uint32_t j = 0; j < 3u; ++j) if (!RetainedRecipeScaleValue(recipe.Word(RecipeScale, i, j))) return false;
        if (!RetainedRecipeValues(recipe, RecipeRotation, i, 0u, 9u, -1.0f, 1.0f) ||
            !RetainedRecipeValues(recipe, RecipeTranslation, i, 0u, 3u, -4096.0f, 4096.0f)) return false;
    }
    std::vector<bool> used_srts(srt_count);
    return RetainedRecipePrimitives(recipe, used_srts) && RetainedRecipePlacements(recipe, used_srts) &&
        std::find(used_srts.begin(), used_srts.end(), false) == used_srts.end();
}

bool ValidateRetainedProducerRecipe(const RetainedRecipe& recipe, std::uint32_t triangles) {
    if (!RetainedRecipeCommon(recipe, triangles) || recipe.Count(RecipeProducerLanes) != triangles ||
        recipe.Count(RecipeAssembly) != 1u || !RetainedRecipeSrt(recipe, RecipeAssembly, 0u, 0u)) return false;
    std::vector<bool> used_placements(recipe.Count(RecipePlacement)), used_faces(recipe.Count(RecipeFace));
    for (std::uint32_t i = 0; i < triangles; ++i) {
        const auto placement = recipe.Word(RecipeWork, i), face = recipe.Word(RecipeWork, i, 1u);
        if (placement >= used_placements.size()) return false;
        const auto primitive = recipe.Word(RecipePlacement, placement);
        if (face < recipe.FaceBegin(primitive) || face >= recipe.FaceEnd(primitive)) return false;
        used_placements[placement] = true;
        used_faces[face] = true;
        const auto count = recipe.Word(RecipeFace, face, 1u);
        for (std::uint32_t lane = 0; lane < 3u; ++lane)
            if (recipe.Word(RecipeProducerLanes, i, lane) >= count) return false;
    }
    return std::find(used_placements.begin(), used_placements.end(), false) == used_placements.end() &&
        std::find(used_faces.begin(), used_faces.end(), false) == used_faces.end();
}

// The source noise table uses this fixed seed, warm-up, and strict-swap order.
std::array<std::uint32_t, 256> RetainedRecipePermutation() {
    std::array<std::uint32_t, 256> values{}, order{};
    constexpr std::uint32_t initial = 146u;
    auto seed = initial;
    auto next = [&] {
        const auto a = seed * 0x343fdu + 0x269ec3u;
        seed = a * 0x343fdu + 0x269ec3u;
        return (seed >> 10u) & 0xffffu;
    };
    for (int i = 0; i < 3; ++i) { next(); seed ^= initial; }
    next();
    for (std::uint32_t i = 0; i < order.size(); ++i) { order[i] = i; values[i] = next(); }
    for (std::size_t i = 0; i + 1u < order.size(); ++i)
        for (std::size_t j = i + 1u; j < order.size(); ++j) if (values[i] > values[j]) {
            std::swap(values[i], values[j]);
            std::swap(order[i], order[j]);
        }
    return order;
}

bool RetainedRecipeNoise(const RetainedRecipe& recipe) {
    if (recipe.Count(RecipePermutation) != 512u || recipe.Count(RecipeGradients) != 16u) return false;
    static const auto permutation = RetainedRecipePermutation();
    for (std::uint32_t i = 0; i < recipe.Count(RecipePermutation); ++i)
        if (recipe.Word(RecipePermutation, i) != permutation[i % permutation.size()]) return false;
    for (std::uint32_t i = 0; i < recipe.Count(RecipeGradients); ++i)
        for (std::uint32_t j = 0; j < 3u; ++j)
            if (recipe.Word(RecipeGradients, i, j) != std::bit_cast<std::uint32_t>(kRetainedRecipeGradients[i][j])) return false;
    return true;
}

bool RetainedRecipeReceiverBranch(const RetainedRecipe& recipe, std::uint32_t branch) {
    const auto flags = recipe.Word(RecipeBranch, branch);
    if (flags > 15u || !(flags & 4u) || !RetainedRecipeSrt(recipe, RecipeBranch, branch, 13u) ||
        !RetainedRecipeSrt(recipe, RecipeBranch, branch, 31u)) return false;
    for (std::uint32_t i = 28u; i < 31u; ++i) if (recipe.Word(RecipeBranch, branch, i)) return false;
    if (flags & 1u) return RetainedRecipeValues(recipe, RecipeBranch, branch, 1u, 3u, -128.0f, 128.0f) &&
        RetainedRecipeValues(recipe, RecipeBranch, branch, 4u, 3u, 0x1p-16f, 256.0f) &&
        RetainedRecipeValues(recipe, RecipeBranch, branch, 7u, 3u, 0x1p-16f, 16.0f) &&
        RetainedRecipeValues(recipe, RecipeBranch, branch, 10u, 3u, -1.0f, 1.0f);
    for (std::uint32_t i = 1u; i < 13u; ++i) if (recipe.Word(RecipeBranch, branch, i)) return false;
    return true;
}

bool RetainedRecipeReceiverNormals(const RetainedRecipe& recipe, std::uint32_t fragments) {
    if (recipe.Count(RecipeNormalStart) != 4u * fragments + 1u || recipe.Word(RecipeNormalStart, 0u) ||
        recipe.Count(RecipeNormalFace) > 16u * fragments) return false;
    using Alias = std::pair<std::uint32_t, RetainedCornerKey>;
    struct Neighbors { std::array<std::uint32_t, 4> ids{}; std::uint32_t size = 0u; };
    std::map<Alias, Neighbors> aliases;
    auto key = [&](std::uint32_t fragment, std::uint32_t corner) {
        return Alias{recipe.Word(RecipeWork, fragment), RetainedRecipeCorner(recipe, recipe.Word(RecipeWork, fragment, 1u), corner)};
    };
    for (std::uint32_t fid = 0; fid < fragments; ++fid) for (std::uint32_t j = 0; j < 4u; ++j) {
        auto& neighbors = aliases[key(fid, j)];
        if (neighbors.size == neighbors.ids.size()) return false;
        neighbors.ids[neighbors.size++] = fid;
    }
    std::uint32_t end = 0u;
    for (std::uint32_t fid = 0; fid < fragments; ++fid) for (std::uint32_t j = 0; j < 4u; ++j) {
        const auto& neighbors = aliases.at(key(fid, j));
        const auto next = recipe.Word(RecipeNormalStart, 4u * fid + j + 1u);
        if (next != end + neighbors.size || next > recipe.Count(RecipeNormalFace)) return false;
        for (std::uint32_t i = 0; i < neighbors.size; ++i)
            if (recipe.Word(RecipeNormalFace, end + i) != neighbors.ids[i]) return false;
        end = next;
    }
    return end == recipe.Count(RecipeNormalFace);
}

bool ValidateRetainedReceiverRecipe(const RetainedRecipe& recipe, std::uint32_t fragments,
                                    const std::vector<RetainedRow>& rows, std::size_t first_camera, std::uint32_t receivers) {
    const auto branches = recipe.Count(RecipeBranch);
    if (!RetainedRecipeCommon(recipe, fragments) || branches != recipe.Count(RecipePrimitive) ||
        recipe.Count(RecipeFace) != fragments || recipe.Count(RecipeReceiverFirst) != receivers ||
        recipe.Count(RecipeShape) != receivers || recipe.Count(RecipeMotionCenter) != receivers ||
        recipe.Count(RecipeDelay) != receivers || recipe.Count(RecipeRotationRate) != receivers) return false;
    std::uint32_t branch = 0u;
    for (std::uint32_t receiver = 0; receiver < receivers; ++receiver) {
        const auto& row = rows[first_camera + receiver];
        const auto first = row.first_vertex / 24u, past = first + row.vertex_count / 24u;
        if (recipe.Word(RecipeReceiverFirst, receiver) != first ||
            !RetainedRecipeValues(recipe, RecipeShape, receiver, 0u, 1u, 0.5f, 1.0f) ||
            !RetainedRecipeValues(recipe, RecipeShape, receiver, 1u, 1u, 0.001f, 2.0f) ||
            !RetainedRecipeValues(recipe, RecipeMotionCenter, receiver, 0u, 3u, -128.0f, 128.0f) ||
            !RetainedRecipeValues(recipe, RecipeDelay, receiver, 0u, 1u, 0.0f, 16.0f) ||
            !RetainedRecipeValues(recipe, RecipeDelay, receiver, 1u, 1u, 0.0f, 4.0f) ||
            !RetainedRecipeValues(recipe, RecipeDelay, receiver, 2u, 1u, 0.125f, 2.0f) ||
            !RetainedRecipeValues(recipe, RecipeDelay, receiver, 3u, 1u, 0.0f, 4.0f) ||
            !RetainedRecipeValues(recipe, RecipeRotationRate, receiver, 0u, 3u, 0.0f, 8.0f)) return false;
        const auto first_branch = branch;
        auto fragment = first;
        for (; branch < branches && (recipe.Word(RecipeBranch, branch) >> 3u) == receiver; ++branch) {
            const auto end = recipe.FaceEnd(branch);
            if (branch - first_branch >= 4u || !RetainedRecipeReceiverBranch(recipe, branch) ||
                recipe.FaceBegin(branch) != fragment || end > past) return false;
            for (; fragment < end; ++fragment)
                if (recipe.Word(RecipeWork, fragment) != branch || recipe.Word(RecipeWork, fragment, 1u) != fragment) return false;
        }
        if (branch == first_branch || fragment != past) return false;
    }
    return branch == branches && RetainedRecipeReceiverNormals(recipe, fragments) && RetainedRecipeNoise(recipe);
}
