// Independent, bounded RGR2 arithmetic admission over immutable packet rows.
struct RetainedDeformedGeometry : RetainedStaticGeometry {
    using Key = std::array<std::uint32_t, 4>;
    struct Vertex { V position, bypass, uv, normal{}; };
    struct Face { Key order; std::array<std::size_t, 4> lanes; };

    float Dot(const V& a, const V& b) {
        return Stage(Stage(Stage(a[0]*b[0]) + Stage(a[1]*b[1])) + Stage(a[2]*b[2]));
    }

    V Noise(const V& p) {
        static const auto permutation = RetainedRecipePermutation();
        std::array<std::uint32_t, 3> cell{};
        V weight{};
        for (std::size_t i = 0; i < 3u; ++i) {
            if (!finite || std::abs(p[i]) > 1024.0f) {
                finite = false;
                return {};
            }
            const float low = std::floor(p[i]);
            const float t = Stage(p[i]-low);
            cell[i] = static_cast<std::uint32_t>(static_cast<std::int32_t>(low)) & 255u;
            const float q3 = Stage(Stage(t*t)*t), polynomial = Stage(10.0f+Stage(t*Stage(Stage(6.0f*t)-15.0f)));
            weight[i] = Stage(q3*polynomial);
        }
        V result{};
        auto lookup = [&](std::uint32_t index) { return permutation[index & 255u]; };
        for (std::uint32_t z = 0u; z < 2u; ++z) for (std::uint32_t y = 0u; y < 2u; ++y)
            for (std::uint32_t x = 0u; x < 2u; ++x) {
                const auto index = lookup(lookup(lookup(cell[0]+x)+cell[1]+y)+cell[2]+z) & 15u;
                const auto a = x ? weight[0] : Stage(1.0f-weight[0]);
                const auto b = y ? weight[1] : Stage(1.0f-weight[1]);
                const auto c = z ? weight[2] : Stage(1.0f-weight[2]);
                const auto w = Stage(Stage(a*b)*c);
                for (std::size_t k = 0; k < 3u; ++k)
                    result[k] = Stage(result[k]+Stage(w*kRetainedRecipeGradients[index][k]));
            }
        return result;
    }

    bool Bend(std::vector<Vertex>& vertices, std::uint32_t a, std::uint32_t b, std::uint32_t extra) {
        auto low = vertices.front().position[1], high = low;
        for (const auto& vertex : vertices) {
            const auto y = vertex.position[1];
            if (y < low || (y == low && std::signbit(y))) low = y;
            if (y > high || (y == high && !std::signbit(y))) high = y;
        }
        const float span = Stage(high-low);
        if (span < 0x1p-10f || recipe.Word(RecipeExtra, extra) != std::bit_cast<std::uint32_t>(low) ||
            recipe.Word(RecipeExtra, extra, 1u) != std::bit_cast<std::uint32_t>(high)) return false;
        const auto first = Transform(a), second = Transform(b);
        for (auto& vertex : vertices) {
            const auto& p = vertex.position;
            const float t = std::clamp(Stage(Stage(p[1]-low)/span), 0.0f, 1.0f);
            const auto left = Apply(p, first), right = Apply(p, second);
            for (std::size_t k = 0; k < 3u; ++k)
                vertex.position[k] = Stage(left[k]+Stage(Stage(right[k]-left[k])*t));
        }
        return finite;
    }

    bool Project(std::vector<Vertex>& vertices, const std::vector<Face>& faces, const Srt& srt) {
        std::vector<bool> assigned(vertices.size());
        for (const auto& face : faces) {
            const auto& lanes = face.lanes;
            const auto n = Cross(vertices[lanes[0]].position, vertices[lanes[1]].position, vertices[lanes[2]].position);
            std::size_t axis = 0;
            for (std::size_t k = 1u; k < 3u; ++k) if (std::abs(n[k]) > std::abs(n[axis])) axis = k;
            const float sign = n[axis] > 0.0f ? 1.0f : -1.0f;
            for (auto lane : lanes) {
                auto& v = vertices[lane];
                const auto [x, y, z] = Apply(v.position, srt);
                const auto uv = axis == 0u ? V{sign*z, -y, 0} : axis == 1u ? V{x, -sign*z, 0} : V{-sign*x, -y, 0};
                using Words = std::array<std::uint32_t, 3>;
                if (assigned[lane] && std::bit_cast<Words>(uv) != std::bit_cast<Words>(v.uv)) return false;
                assigned[lane] = true;
                v.uv = uv;
            }
        }
        return finite;
    }

    bool CheckFaces(std::vector<Vertex>& vertices, std::vector<Face>& faces) {
        std::sort(faces.begin(), faces.end(), [](const auto& a, const auto& b) { return a.order < b.order; });
        for (const auto& face : faces) {
            const auto& ids = face.lanes;
            const auto& center = vertices[ids[0]];
            for (std::size_t k = 1u; k < 3u; ++k) {
                const auto& a = vertices[ids[k]];
                const auto& b = vertices[ids[k+1u]];
                if (Dot(Cross(center.position, a.position, b.position), Cross(center.bypass, a.bypass, b.bypass)) <= 0) return false;
            }
            for (std::size_t k = 0; k < 4u; ++k) {
                auto& v = vertices[ids[k]];
                const auto& a = vertices[ids[(k+1u)%4u]].position;
                const auto& b = vertices[ids[(k+3u)%4u]].position;
                V da{}, db{};
                for (std::size_t j = 0; j < 3u; ++j) {
                    da[j] = Stage(a[j]-v.position[j]);
                    db[j] = Stage(b[j]-v.position[j]);
                }
                const auto aa = Dot(da, da), bb = Dot(db, db);
                if (std::min(aa, bb) < 0x1p-24f) return false;
                const auto n = Cross(v.position, a, b);
                const auto weight = Stage(1.0f/Stage(aa*bb));
                for (std::size_t j = 0; j < 3u; ++j) v.normal[j] = Stage(v.normal[j]+Stage(n[j]*weight));
            }
        }
        for (const auto& v : vertices) {
            if (Dot(v.normal, v.normal) < 0x1p-20f) return false;
        }
        return finite;
    }

    bool Check() {
        const auto assembly = Transform(0u, true);
        for (std::uint32_t i = 0u; i < recipe.Count(RecipePlacement); ++i) {
            const auto proto = recipe.Word(RecipePlacement, i);
            const auto prototype = Transform(recipe.Word(RecipePrimitive, proto, 3u));
            std::map<Key, std::size_t> aliases;
            std::vector<Face> faces;
            std::vector<Vertex> vertices;
            for (auto f = recipe.FaceBegin(proto); f < recipe.FaceEnd(proto); ++f) {
                Face face{};
                Key minimum{32u,32u,32u,6u};
                for (auto lane = 0u; lane < 4u; ++lane) {
                    const auto key = RetainedRecipeCorner(recipe, f, lane);
                    const auto [entry, inserted] = aliases.emplace(key, vertices.size());
                    if (inserted) {
                        const auto basis = Basis(proto, f, lane, prototype);
                        const auto p = Apply(basis.p, prototype);
                        vertices.push_back(Vertex{p,p,basis.uv,{}});
                    }
                    face.lanes[lane] = entry->second;
                    minimum = std::min(minimum, key);
                }
                face.order = {minimum[3],minimum[0],minimum[1],minimum[2]};
                faces.push_back(face);
            }
            const auto first = recipe.Word(RecipePlacement, i, 1u), count = recipe.Word(RecipePlacement, i, 2u);
            for (auto step = first; step < first+count; ++step) {
                const auto op = recipe.Word(RecipeStep, step), a = recipe.Word(RecipeStep, step, 1u);
                const auto b = recipe.Word(RecipeStep, step, 2u), c = recipe.Word(RecipeStep, step, 3u);
                if (op == 6u) {
                    if (!Bend(vertices, a, b, c)) return false;
                } else if (op == 7u) {
                    const auto domain = Load(RecipeExtra, a, 0u), amplitude = Load(RecipeExtra, b, 0u);
                    for (auto& v : vertices) {
                        const auto p = v.position;
                        const auto noise = Noise({Stage(p[0]*domain[0]),Stage(p[1]*domain[1]),Stage(p[2]*domain[2])});
                        for (std::size_t k = 0; k < 3u; ++k)
                            v.position[k] = Stage(p[k]+Stage(noise[k]*amplitude[k]));
                    }
                } else {
                    const auto srt = Transform(b);
                    if (op == 0u) for (auto& v : vertices) {
                        v.position = Apply(v.position, srt);
                        v.bypass = Apply(v.bypass, srt);
                    }
                    if (op == 1u) for (auto& v : vertices) v.uv = Apply(v.uv, srt);
                    if (op == 5u && !Project(vertices, faces, srt)) return false;
                }
                if (!finite) return false;
            }
            for (auto& v : vertices) {
                v.position = Apply(v.position, assembly);
                v.bypass = Apply(v.bypass, assembly);
                for (float x : v.position) if (std::abs(x) > 128.0f) return false;
                for (float x : v.uv) if (std::abs(x) > 4096.0f) return false;
            }
            if (!CheckFaces(vertices, faces)) return false;
        }
        return finite;
    }
};
