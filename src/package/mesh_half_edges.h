#pragma once

// Half-edge operations adapt GenMesh at fr_public
// 8c8f82c2ae01133370e649bbc05916e7aceecadd.
// Copyright (c) 2002-2012, Dierk Ohlerich, Fabian Giesen, Christoph Muetze,
// Tammo Hinrichs. All rights reserved.
// Redistribution and use in source and binary forms, with or without
// modification, are permitted provided that the following conditions are met:
// 1. Redistributions of source code must retain the above copyright notice,
//    this list of conditions and the following disclaimer.
// 2. Redistributions in binary form must reproduce the above copyright notice,
//    this list of conditions and the following disclaimer in the documentation
//    and/or other materials provided with the distribution.
// THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
// AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
// IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
// ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE
// LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
// CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
// SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
// INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
// CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
// ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
// POSSIBILITY OF SUCH DAMAGE.

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <vector>

namespace nw::package::mesh {
struct HalfEdges {
    std::vector<std::uint32_t> vertex, next, previous, face, parent, anchor;
    bool valid = true;

    explicit HalfEdges(std::uint32_t sectors) : anchor{0u, 1u} {
        for (std::uint32_t i = 0u; i < sectors; ++i) parent.push_back(i);
        for (std::uint32_t i = 0u; i < sectors; ++i) {
            const auto before = (i + sectors - 1u) % sectors;
            const auto after = (i + 1u) % sectors;
            Push({i, after}, {2u * after, 2u * before + 1u},
                 {2u * before, 2u * after + 1u}, {0u, 1u});
        }
    }

    void Push(std::array<std::uint32_t, 2u> vertices, std::array<std::uint32_t, 2u> successors,
              std::array<std::uint32_t, 2u> predecessors, std::array<std::uint32_t, 2u> faces) {
        vertex.insert(vertex.end(), vertices.begin(), vertices.end());
        next.insert(next.end(), successors.begin(), successors.end());
        previous.insert(previous.end(), predecessors.begin(), predecessors.end());
        face.insert(face.end(), faces.begin(), faces.end());
    }

    std::uint32_t NewVertex() {
        const auto id = static_cast<std::uint32_t>(parent.size());
        parent.push_back(id);
        return id;
    }

    std::uint32_t NewAlias(std::uint32_t source) {
        const auto id = static_cast<std::uint32_t>(parent.size());
        parent.push_back(parent[source]);
        return id;
    }

    std::uint32_t NextVertex(std::uint32_t h) const { return previous[h] ^ 1u; }

    std::vector<std::uint32_t> Loop(std::uint32_t first, bool around_vertex = false) {
        std::vector<std::uint32_t> result;
        auto h = first;
        for (std::size_t step = 0u; step <= vertex.size(); ++step) {
            if (h >= vertex.size() || std::find(result.begin(), result.end(), h) != result.end()) break;
            result.push_back(h);
            h = around_vertex ? NextVertex(h) : next[h];
            if (h == first) return result;
        }
        valid = false;
        return {};
    }

    std::vector<std::uint32_t> Corners(std::uint32_t f) {
        std::vector<std::uint32_t> result;
        for (const auto h : Loop(anchor[f])) result.push_back(vertex[h]);
        return result;
    }

    void Bridge(std::uint32_t a, std::uint32_t d, std::uint32_t new_vertex) {
        a ^= 1u;
        const auto e = static_cast<std::uint32_t>(vertex.size());
        auto p0 = previous[d], n1 = next[a];
        const auto old_vertex = vertex[n1];
        if (old_vertex != vertex[d]) { valid = false; return; }
        if (n1 == d) { p0 = e + 1u; n1 = e; }
        Push({new_vertex, old_vertex}, {d, n1}, {p0, a}, {face[d], face[a]});
        previous[d] = next[p0] = e;
        previous[n1] = next[a] = e + 1u;
        for (const auto tail : {e, e + 1u}) {
            const auto target = vertex[tail];
            for (const auto h : Loop(tail, true)) vertex[h] = target;
        }
    }

    void Split(std::uint32_t i0, std::uint32_t i1) {
        const auto p0 = previous[i0], p1 = previous[i1];
        const auto f0 = face[i0], f1 = static_cast<std::uint32_t>(anchor.size());
        if (f0 != face[i1] || i0 == i1) { valid = false; return; }
        const auto e = static_cast<std::uint32_t>(vertex.size());
        Push({vertex[i1], vertex[i0]}, {i0, i1}, {p1, p0}, {f0, f0});
        previous[i0] = next[p1] = e;
        previous[i1] = next[p0] = e + 1u;
        anchor[f0] = i0;
        anchor.push_back(i1);
        for (const auto h : Loop(i1)) face[h] = f1;
    }
};
} // namespace nw::package::mesh
