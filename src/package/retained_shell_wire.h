#pragma once

// Ordered source subdivision adapts GenMesh at fr_public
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

#include "mesh_half_edges.h"
#include <bit>
#include <cmath>
#include <span>

namespace nw::package::shellwire {
using Word = std::uint32_t;
using Stencil = std::array<Word,24>;
inline constexpr Word kMagic=0x31485352u, kFlags=0x1000au, kMaxBytes=160u*1024u;
inline constexpr Word kAbsent=0xffffffffu;

struct Program {
    std::vector<std::array<Word,8>> levels;
    std::vector<Stencil> stencils;
    std::vector<std::array<Word,4>> faces;
    bool valid=false;
};

struct Topology : mesh::HalfEdges {
    std::vector<Word> alias_next,index,start,old,crease,center,last;

    Topology() : mesh::HalfEdges(0u) {
        constexpr std::array<std::array<Word,2>,24> links={{{0,12},{1,20},{2,8},{3,16},{4,15},{5,23},{6,11},{7,19},
            {2,21},{3,3},{7,7},{6,22},{0,17},{1,1},{5,5},{4,18},{3,9},{0,0},{4,4},{7,10},{1,13},{2,2},{6,6},{5,14}}};
        constexpr std::array<std::array<Word,8>,6> faces={{{16,15,18,23,20,11,22,19},{1,1,7,17,5,3,3,21},
            {8,4,0,0,11,13,17,14},{10,5,2,20,13,8,19,22},{12,6,4,2,15,9,21,10},{14,7,6,16,9,12,23,18}}};
        anchor.clear();
        for (Word i=0u;i<24u;++i) {
            parent.push_back(links[i][0]); alias_next.push_back(links[i][1]); index.push_back(i);
            start.push_back(kAbsent); old.push_back(kAbsent);
        }
        vertex.resize(24); next.resize(24); previous.resize(24); face.resize(24); crease.assign(12,32u);
        for (Word f=0u;f<6u;++f) {
            const auto& row=faces[f]; anchor.push_back(row[0]);
            for (Word i=0u;i<4u;++i) {
                const auto e=row[2u*i]; vertex[e]=row[2u*i+1u]; face[e]=f;
                next[e]=row[2u*((i+1u)%4u)]; previous[e]=row[2u*((i+3u)%4u)];
            }
        }
    }

    Word Add(Word source=kAbsent) {
        const auto id=static_cast<Word>(parent.size());
        if (source==kAbsent) {
            parent.push_back(id); alias_next.push_back(id); start.push_back(kAbsent); old.push_back(kAbsent);
        } else {
            parent.push_back(parent[source]); alias_next.push_back(alias_next[source]);
            start.push_back(start[source]); old.push_back(old[source]);
        }
        index.push_back(id);
        return id;
    }

    Word PreviousVertex(Word e) const { return next[e^1u]; }

    void FixCycle(Word first_edge) {
        const auto first=index[vertex[first_edge]];
        auto current=first, e=first_edge;
        parent[current]=alias_next[current]=first;
        for (unsigned visit=0u;visit<16u;++visit) {
            vertex[e]=current; e=NextVertex(e);
            const auto following=index[vertex[e]];
            if (crease[e/2u]) {
                if (following!=current && following!=first) {
                    alias_next[current]=following; parent[following]=first; alias_next[following]=first;
                }
                current=following;
            }
            if (e==first_edge) return;
        }
        valid=false;
    }

    std::array<Word,2> AliasBridge(Word a,Word d,Word added) {
        a^=1u;
        const auto e=static_cast<Word>(vertex.size());
        auto p0=previous[d], n1=next[a];
        const auto original=vertex[n1];
        parent[added]=alias_next[added]=added;
        Word flags=0u,last_crease=kAbsent;
        if (n1==d) {p0=e+1u;n1=e;}
        else {
            auto h=n1;
            for (unsigned visit=0u;h!=d && visit<16u;++visit) {
                if (crease[h/2u]) {flags|=crease[h/2u];last_crease=h;}
                h=PreviousVertex(h);
            }
            if (h!=d) {valid=false;return {};}
        }
        Push({added,original},{d,n1},{p0,a},{face[d],face[a]}); crease.push_back(flags);
        previous[d]=next[p0]=e; previous[n1]=next[a]=e+1u;
        if (flags) {
            const auto copy=Add(vertex[PreviousVertex(last_crease)^1u]);
            vertex[last_crease]=copy;
        }
        FixCycle(e); FixCycle(e+1u);
        return {vertex[e],vertex[n1]};
    }

    std::vector<Word> Active() const {
        auto result=vertex;
        std::sort(result.begin(),result.end()); result.erase(std::unique(result.begin(),result.end()),result.end());
        return result;
    }

    bool Subdivide(Program& program,Word level) {
        const auto before=Active();
        const auto original_count=static_cast<Word>(parent.size());
        std::vector<Word> ordinal(original_count,kAbsent);
        for (Word i=0u;i<before.size();++i) ordinal[before[i]]=i;
        for (Word i=0u;i<original_count;++i) {start[i]=kAbsent;old[i]=i;}
        center.assign(anchor.size(),kAbsent); last.assign(anchor.size(),kAbsent);
        std::vector<std::vector<Word>> centers;
        std::array<std::vector<Stencil>,2> planes;
        const auto assign=[&](unsigned plane,Word target,Word kind,const std::vector<Word>& refs) {
            if (refs.size()>21u) {valid=false;return;}
            if (planes[plane].size()<=target) planes[plane].resize(std::size_t(target)+1u);
            auto& row=planes[plane][target];
            if (row[0]) {valid=false;return;}
            row[0]=kind;row[1]=static_cast<Word>(refs.size());
            for (std::size_t j=0u;j<refs.size();++j) {
                if (refs[j]>=ordinal.size() || ordinal[refs[j]]==kAbsent) {valid=false;return;}
                row[j+2u]=ordinal[refs[j]];
            }
        };
        for (Word f=0u;f<anchor.size() && valid;++f) {
            const auto c=Add();center[f]=c;
            std::vector<Word> refs;
            for (const auto e:Loop(anchor[f])) {
                const auto v=vertex[e];refs.push_back(v);
                if (index[v]==v) {
                    const auto copy=Add(v);start[v]=e;old[v]=v;index[v]=copy;old[copy]=v;
                }
            }
            if (refs.size()!=4u) return false;
            if (centers.size()<=c) centers.resize(std::size_t(c)+1u);
            centers[c]=refs;assign(0u,c,1u,refs);assign(1u,c,1u,refs);
        }
        for (Word v=0u;v<original_count && valid;++v) {
            if (index[v]==v || start[v]==kAbsent) continue;
            std::vector<Word> refs{v};Word flags=0u,degree=0u;
            for (const auto e:Loop(start[v],true)) {
                refs.push_back(vertex[e^1u]);
                const auto& corners=centers[center[face[e]]];refs.insert(refs.end(),corners.begin(),corners.end());
                if (vertex[e]==v) flags|=crease[e/2u];
                ++degree;
            }
            if (degree!=3u && degree!=4u) return false;
            assign(0u,index[v],degree-1u,refs);
            assign(1u,index[v],flags?5u:degree-1u,flags?std::vector<Word>{v}:refs);
        }
        const auto old_edges=static_cast<Word>(vertex.size());
        for (Word e=0u;e<old_edges && valid;e+=2u) {
            const auto added=Add();const auto pair=AliasBridge(NextVertex(e^1u),PreviousVertex(e^1u),added);
            if (!valid) return false;
            const std::array<Word,2> a={old[vertex[e]],old[vertex[next[next[e]]]]};
            const std::array<Word,2> b={old[vertex[previous[e^1u]]],old[vertex[next[e^1u]]]};
            const auto f0=face[e],f1=face[e^1u];
            for (unsigned side=0u;side<(crease[e/2u]?2u:1u);++side) {
                const auto& ends=side?b:a;std::vector<Word> refs{ends[0],ends[1]};
                for (auto f:{f0,f1}) refs.insert(refs.end(),centers[center[f]].begin(),centers[center[f]].end());
                assign(0u,pair[side],4u,refs);
                assign(1u,pair[side],crease[e/2u]?6u:4u,crease[e/2u]?std::vector<Word>{ends[0],ends[1]}:refs);
            }
            last[f0]=e;last[f1]=previous[e^1u];
        }
        const auto old_faces=static_cast<Word>(anchor.size());
        for (Word f=0u;f<old_faces && valid;++f) {
            const auto first=last[f];auto e=first;std::array<Word,4> selected{};
            for (auto& h:selected) {e=next[e];h=e;e=next[e];}
            if (e!=first) return false;
            AliasBridge(NextVertex(selected[0]),selected[0],center[f]);
            for (std::size_t j=1u;j<selected.size() && valid;++j) {
                const auto before_edge=previous[previous[previous[selected[j]]]];
                Split(before_edge,selected[j]);crease.push_back(0u);
            }
        }
        for (Word v=0u;v<parent.size();++v) {
            if (index[v]==v) {parent[v]=index[parent[v]];alias_next[v]=index[alias_next[v]];}
            else parent[v]=alias_next[v]=v;
        }
        for (auto& v:vertex) v=index[v];
        for (Word v=0u;v<index.size();++v) index[v]=v;
        const auto after=Active();std::vector<Word> groups;
        for (auto v:after) groups.push_back(parent[v]);
        std::sort(groups.begin(),groups.end());groups.erase(std::unique(groups.begin(),groups.end()),groups.end());
        const auto n=1u<<level;
        if (!valid || after.size()!=6u*(n+1u)*(n+1u) || groups.size()!=6u*n*n+2u || anchor.size()!=6u*n*n) return false;
        const auto offset=static_cast<Word>(program.stencils.size()), count=static_cast<Word>(after.size());
        program.levels.push_back({level,static_cast<Word>(before.size()),count,static_cast<Word>(groups.size()),offset,offset+count,count,0u});
        for (const auto& plane:planes) for (auto v:after) {
            if (v>=plane.size() || !plane[v][0]) return false;
            program.stencils.push_back(plane[v]);
        }
        return true;
    }
};

inline Program Build(unsigned levels) {
    Program result;
    if (levels<1u || levels>3u) return result;
    Topology mesh;
    for (unsigned i=1u;i<=levels;++i) if (!mesh.Subdivide(result,i)) return {};
    const auto active=mesh.Active();std::vector<Word> ordinal(mesh.parent.size(),kAbsent);
    for (Word i=0u;i<active.size();++i) ordinal[active[i]]=i;
    for (Word f=0u;f<mesh.anchor.size();++f) {
        const auto corners=mesh.Corners(f);
        if (!mesh.valid || corners.size()!=4u) return {};
        result.faces.push_back({ordinal[corners[1]],ordinal[corners[0]],ordinal[corners[3]],ordinal[corners[2]]});
    }
    result.valid=true;
    return result;
}

inline const Program& Canonical(unsigned levels) {
    static const std::array<Program,3> programs={Build(1u),Build(2u),Build(3u)};
    return programs[levels-1u]; // Callers validate the three-value control first.
}

inline Word ReadWord(std::span<const std::uint8_t> bytes,std::size_t word) {
    const auto i=4u*word;
    return Word(bytes[i])|(Word(bytes[i+1u])<<8u)|(Word(bytes[i+2u])<<16u)|(Word(bytes[i+3u])<<24u);
}

struct Shape {
    Word owner=0u,ordinal=0u,levels=0u,material=0u,aliases=0u,triangles=0u;
};

inline bool Decode(std::span<const std::uint8_t> bytes,Shape& result) {
    if (bytes.size()<64u || bytes.size()>kMaxBytes || bytes.size()%4u) return false;
    const auto word=[&](std::size_t i) {return ReadWord(bytes,i);};
    const auto levels=word(4u);
    if (word(0u)!=kMagic || word(1u)!=1u || !word(2u) || word(3u)>3u || levels<1u || levels>3u ||
        word(5u)>65535u || word(6u) || word(7u)!=kFlags || word(13u)!=bytes.size()/4u || word(14u) || word(15u)) return false;
    const auto first=std::bit_cast<float>(word(8u)),second=std::bit_cast<float>(word(9u));
    const auto exponent=(word(8u)>>23u)&255u;
    if ((word(8u)&0x807fffffu) || exponent<127u || exponent>136u || first<1.0f || first>512.0f ||
        !std::isfinite(second) || second<1.0f || second>64.0f) return false;
    const auto& program=Canonical(levels);
    if (!program.valid) return false;
    const auto stencil=16u+8u*levels, faces=stencil+24u*static_cast<Word>(program.stencils.size());
    if (word(10u)!=16u || word(11u)!=stencil || word(12u)!=faces ||
        word(13u)!=faces+4u*program.faces.size()) return false;
    std::size_t at=16u;
    for (const auto& row:program.levels) for (auto v:row) if (word(at++)!=v) return false;
    for (const auto& row:program.stencils) for (auto v:row) if (word(at++)!=v) return false;
    for (const auto& row:program.faces) for (auto v:row) if (word(at++)!=v) return false;
    result={word(2u),word(3u),levels,word(5u),program.levels.back()[2],2u*static_cast<Word>(program.faces.size())};
    return at==bytes.size()/4u;
}
} // namespace nw::package::shellwire
