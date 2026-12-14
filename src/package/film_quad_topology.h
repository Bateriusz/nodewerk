#pragma once

#include <utility>
#include <bit>
#include "mesh_half_edges.h"

namespace nw::package::filmwire {
using QuadLatticePoint = std::array<std::uint32_t,3>;
using QuadLatticeRow = std::array<std::uint32_t,5>; // side followed by four packed corners

inline std::uint32_t QuadLatticeCount(unsigned kind, const QuadLatticePoint& dims, unsigned sides) {
    const auto [x,y,z]=dims;
    if (!kind) return x*z*std::popcount(sides);
    return y*z*std::popcount(sides&3u)+x*z*std::popcount((sides>>2u)&3u)+
           x*y*std::popcount((sides>>4u)&3u);
}

struct QuadLattice : mesh::HalfEdges {
    std::vector<QuadLatticePoint> points;
    std::vector<bool> split_edges;

    QuadLattice() : mesh::HalfEdges(4), split_edges(4) {}

    std::uint32_t Skip(std::uint32_t edge,int offset) const {
        for (;offset>0;--offset) edge=next[edge];
        for (;offset<0;++offset) edge=previous[edge];
        return edge;
    }

    void SplitEdge(std::uint32_t edge,unsigned segments) {
        const auto first=points[vertex[edge]], last=points[vertex[next[edge]]];
        split_edges[edge/2u]=true;
        for (unsigned j=1;j<segments && valid;++j) {
            QuadLatticePoint point{};
            for (unsigned axis=0;axis<3;++axis) {
                const auto n=first[axis]*(segments-j)+last[axis]*j;
                if (n%segments) { valid=false; return; }
                point[axis]=n/segments;
            }
            points.push_back(point);
            Bridge(NextVertex(edge^1u),next[edge],NewVertex());
            edge=next[edge];
            split_edges.resize(vertex.size()/2u);
            split_edges[edge/2u]=true;
        }
    }

    void SplitQuad(std::uint32_t edge,unsigned segments,int first,int along) {
        if (segments==1u) return;
        const auto opposite=Skip(edge,first);
        for (const auto e:{opposite,Skip(opposite,2)})
            if (valid && !split_edges[e/2u]) SplitEdge(e,segments);
        for (unsigned j=1;j<segments && valid;++j) {
            const auto corner=Skip(edge,along+1);
            Split(corner,Skip(corner,-3));
            edge=Skip(corner,-along);
        }
        split_edges.resize(vertex.size()/2u);
    }

    void Grid(const QuadLatticePoint& dims) {
        const auto [x,y,z]=dims;
        points={{x,0,0},{x,0,z},{0,0,z},{0,0,0}};
        SplitQuad(anchor[0],z,0,0);
        if (!valid) return;
        SplitQuad(anchor[1],z,0,2);
        std::fill(split_edges.begin(),split_edges.end(),false);
        for (unsigned i=0;i<2u*z && valid;++i) SplitQuad(anchor[i],x,-1,1);
    }

    void Extrude(const std::vector<std::uint32_t>& cap,std::vector<bool>& selected,unsigned axis) {
        const auto border=[&](auto h) {return selected[face[h]] && !selected[face[h^1u]];};
        std::vector<std::uint32_t> rim;
        for (auto f:cap)
            for (auto e:Loop(anchor[f]))
                if (border(e)) rim.push_back(e);
        std::sort(rim.begin(),rim.end());
        for (auto h:rim) {
            if (!valid) return;
            auto q=NextVertex(h);
            for (std::size_t visits=0;!border(q^1u);++visits) {
                if (visits>=vertex.size()) {valid=false;return;}
                q=NextVertex(q);
            }
            points.push_back(points[vertex[h]]);
            Bridge(q,h,NewVertex());
        }
        for (auto h:rim) {
            if (!valid) return;
            Split(next[next[h]],previous[h]);
            selected.push_back(false);
        }
        std::vector<std::uint32_t> moved;
        for (auto f:cap) {
            auto corners=Corners(f);
            moved.insert(moved.end(),corners.begin(),corners.end());
        }
        std::sort(moved.begin(),moved.end());
        moved.erase(std::unique(moved.begin(),moved.end()),moved.end());
        for (auto v:moved) ++points[v][axis];
    }

    void Box(const QuadLatticePoint& dims) {
        points={{1,0,0},{1,1,0},{0,1,0},{0,0,0}};
        std::vector<bool> selected={true,false};
        Extrude({0},selected,2);
        for (unsigned axis=0;axis<3 && valid;++axis) {
            std::vector<std::uint32_t> cap;
            std::fill(selected.begin(),selected.end(),false);
            for (std::uint32_t f=0;f<anchor.size() && valid;++f) {
                const auto corners=Corners(f);
                if (std::all_of(corners.begin(),corners.end(),[&](auto v){return points[v][axis]==1u;})) {
                    selected[f]=true;
                    cap.push_back(f);
                }
            }
            for (unsigned i=1;i<dims[axis] && valid;++i) Extrude(cap,selected,axis);
        }
    }

    bool Ordered(unsigned kind,const QuadLatticePoint& dims,unsigned sides,bool inverted,
                 std::vector<QuadLatticeRow>& result) {
        if (kind) Box(dims);
        else Grid(dims);
        result.clear();
        for (std::uint32_t f=0;f<anchor.size() && valid;++f) {
            auto corners=Corners(f);
            if (corners.size()!=4u) return false;
            const auto& a=points[corners[0]];
            const auto& b=points[corners[1]];
            const auto& c=points[corners[2]];
            unsigned side=0;
            if (kind) {
                for (;side<6;++side) {
                    const auto axis=side/2u, plane=(side&1u)?dims[axis]:0u;
                    if (std::all_of(corners.begin(),corners.end(),[&](auto v){return points[v][axis]==plane;}))
                        break;
                }
                if (side==6u) return false;
            } else {
                const auto diff=[](auto x,auto y){return int(x)-int(y);};
                side=diff(b[2],a[2])*diff(c[0],a[0])-diff(b[0],a[0])*diff(c[2],a[2])>=0;
            }
            if (!(sides&(1u<<side))) continue;
            if (inverted) {
                std::swap(corners[0],corners[1]);
                std::swap(corners[2],corners[3]);
            }
            QuadLatticeRow row{side};
            for (unsigned i=0;i<4;++i) {
                const auto [x,y,z]=points[corners[i]];
                row[i+1u]=x|(y<<10u)|(z<<20u);
            }
            result.push_back(row);
        }
        return valid && result.size()==QuadLatticeCount(kind,dims,sides);
    }
};
} // namespace nw::package::filmwire
