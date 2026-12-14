"""Bounded RSH1 topology and binary32 stencils for an inward six-chart shell.

The ordered half-edge construction is adapted from werkkzeug3/genmesh.cpp at
fr_public 8c8f82c2ae01133370e649bbc05916e7aceecadd. The 24 primitive position/UV
seeds are frozen binary32 words; no host trigonometry or final geometry stream
is an input. First groups describe incidence and never replace physical aliases.

Copyright (c) 2002-2012, Dierk Ohlerich, Fabian Giesen, Christoph Muetze,
Tammo Hinrichs. All rights reserved.
Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:
1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.
THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
"""
from dataclasses import dataclass, replace
from functools import lru_cache
import math
import struct

TYPE = 'retained_subdivided_shell_v1'
RESOURCE_NAME = 'subdivided_shell_recipe'
MAGIC, VERSION, FLAGS = 0x31485352, 1, 0x0001000a
SLOT, WORK_A_SLOT, WORK_B_SLOT = 15, 16, 17
WORK_A, WORK_B, ROOT = 164, 165, 54
MAX_BYTES = 160*1024
HEADER_WORDS, LEVEL_WORDS, ROW_WORDS = 16, 8, 24

SEED_WORDS = (
    (0x3f000000, 0xbeffffff, 0xbf000000, 0x40000000, 0x3f800000),
    (0x3f000000, 0x3f000000, 0xbf000000, 0x40000000, 0x00000000),
    (0xbf000001, 0x3efffffc, 0xbf000000, 0x3f800000, 0x34000000),
    (0xbf000001, 0xbefffffd, 0xbf000000, 0x3f7fffff, 0x3f7ffffe),
    (0x3f000000, 0xbeffffff, 0x3f000000, 0x40400000, 0x3f800000),
    (0x3f000000, 0x3f000000, 0x3f000000, 0x3f800000, 0x00000000),
    (0xbf000001, 0x3efffffc, 0x3f000000, 0x00000000, 0x34000000),
    (0xbf000001, 0xbefffffd, 0x3f000000, 0xb3800000, 0x3f800000),
    (0xbf000001, 0x3efffffc, 0xbf000000, 0xb3800000, 0x3f800000),
    (0xbf000001, 0xbefffffd, 0xbf000000, 0x3f800000, 0x3f7ffffe),
    (0xbf000001, 0xbefffffd, 0x3f000000, 0x00000000, 0x3f7ffffe),
    (0xbf000001, 0x3efffffc, 0x3f000000, 0x40800000, 0x34000000),
    (0x3f000000, 0xbeffffff, 0xbf000000, 0x3f800000, 0x00000000),
    (0x3f000000, 0x3f000000, 0xbf000000, 0x40000000, 0x00000000),
    (0x3f000000, 0x3f000000, 0x3f000000, 0x40400000, 0x00000000),
    (0x3f000000, 0xbeffffff, 0x3f000000, 0x40400000, 0x3f800000),
    (0xbf000001, 0xbefffffd, 0xbf000000, 0xb3800000, 0x00000000),
    (0x3f000000, 0xbeffffff, 0xbf000000, 0x40000000, 0x3f800000),
    (0x3f000000, 0xbeffffff, 0x3f000000, 0x3f800000, 0x3f800000),
    (0xbf000001, 0xbefffffd, 0x3f000000, 0x40800000, 0x3f7ffffe),
    (0x3f000000, 0x3f000000, 0xbf000000, 0x3f800000, 0x3f800000),
    (0xbf000001, 0x3efffffc, 0xbf000000, 0x3f7fffff, 0x34000000),
    (0xbf000001, 0x3efffffc, 0x3f000000, 0xb3800000, 0x00000000),
    (0x3f000000, 0x3f000000, 0x3f000000, 0x40400000, 0x00000000),
)
_SEED_LINKS = ((0,12),(1,20),(2,8),(3,16),(4,15),(5,23),(6,11),(7,19),
               (2,21),(3,3),(7,7),(6,22),(0,17),(1,1),(5,5),(4,18),
               (3,9),(0,0),(4,4),(7,10),(1,13),(2,2),(6,6),(5,14))
_SEED_FACES = (
    ((16,15),(18,23),(20,11),(22,19)), ((1,1),(7,17),(5,3),(3,21)),
    ((8,4),(0,0),(11,13),(17,14)), ((10,5),(2,20),(13,8),(19,22)),
    ((12,6),(4,2),(15,9),(21,10)), ((14,7),(6,16),(9,12),(23,18)),
)


def _uint(value, low, high, at):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'RSH1 {at}: expected integer in [{low},{high}]')
    return value


def f32(value):
    return struct.unpack('<f', struct.pack('<f', value))[0]


def bits(value):
    return struct.unpack('<I', struct.pack('<f', value))[0]


def value(word):
    return struct.unpack('<f', struct.pack('<I', word))[0]


@dataclass
class _Vertex:
    first: int
    next: int
    index: int
    edge: int = -1
    old: int = -1


class _Topology:
    """Fixed closed source primitive. No payload controls the half-edge graph."""
    def __init__(self):
        self.vertices = [_Vertex(first, following, i) for i,(first,following) in enumerate(_SEED_LINKS)]
        self.edges = [dict(next=[-1,-1],prev=[-1,-1],face=[-1,-1],vert=[-1,-1],crease=32) for _ in range(12)]
        self.faces = [dict(edge=row[0][0],center=-1,last=-1) for row in _SEED_FACES]
        for face, rows in enumerate(_SEED_FACES):
            for i,(edge,vertex) in enumerate(rows):
                for key, entry in (('vert',vertex),('face',face),('next',rows[(i+1)%4][0]),('prev',rows[(i-1)%4][0])):
                    self.set(key,edge,entry)

    def get(self, key, edge):
        return self.edges[edge//2][key][edge&1]

    def set(self, key, edge, entry):
        self.edges[edge//2][key][edge&1] = entry

    def next_vertex(self, edge):
        return self.get('prev',edge)^1

    def previous_vertex(self, edge):
        return self.get('next',edge^1)

    def cycle(self, start, step):
        current = start
        for _ in range(16):
            yield current
            current = step(current)
            if current == start:
                return
        raise ValueError('RSH1 internal closed half-edge cycle')

    def add_vertex(self, source=None):
        ident = len(self.vertices)
        self.vertices.append(_Vertex(ident,ident,ident) if source is None
                             else replace(self.vertices[source],index=ident))
        return ident

    def fix_cycle(self, start):
        first = current = self.vertices[self.get('vert',start)].index
        self.vertices[current].first = self.vertices[current].next = first
        edge = start
        for _ in range(16):
            self.set('vert',edge,current)
            edge = self.next_vertex(edge)
            following = self.vertices[self.get('vert',edge)].index
            if self.edges[edge//2]['crease']:
                if following != current and following != first:
                    self.vertices[current].next = following
                    self.vertices[following].first = first
                    self.vertices[following].next = first
                current = following
            if edge == start:
                return
        raise ValueError('RSH1 internal alias cycle')

    def split_bridge(self, a, d, vertex):
        ident = len(self.edges); self.edges.append({})
        self.vertices[vertex].first = self.vertices[vertex].next = vertex
        a ^= 1
        previous, following = self.get('prev',d), self.get('next',a)
        old = self.get('vert',following)
        crease, last = 0, -1
        if following == d:
            previous, following = 2*ident+1, 2*ident
        else:
            edge = following
            for _ in range(16):
                if edge == d:
                    break
                if self.edges[edge//2]['crease']:
                    crease |= self.edges[edge//2]['crease']; last = edge
                edge = self.previous_vertex(edge)
            else:
                raise ValueError('RSH1 internal bridge cycle')
        self.edges[ident] = dict(vert=[vertex,old],face=[self.get('face',d),self.get('face',a)],
                                next=[d,following],prev=[previous,a],crease=crease)
        for left,right in ((previous,2*ident),(2*ident,d),(a,2*ident+1),(2*ident+1,following)):
            self.set('next',left,right); self.set('prev',right,left)
        if crease:
            copied = self.add_vertex(self.get('vert',self.previous_vertex(last)^1))
            self.set('vert',last,copied)
        self.fix_cycle(2*ident); self.fix_cycle(2*ident+1)
        return self.get('vert',2*ident), self.get('vert',following)

    def split_face(self, a, b):
        pa,pb,face = self.get('prev',a),self.get('prev',b),self.get('face',a)
        edge, new_face = 2*len(self.edges), len(self.faces)
        self.edges.append(dict(vert=[self.get('vert',b),self.get('vert',a)],face=[face,face],
                               next=[a,b],prev=[pb,pa],crease=0))
        for left,right in ((pb,edge),(edge,a),(pa,edge+1),(edge+1,b)):
            self.set('next',left,right); self.set('prev',right,left)
        self.faces.append(dict(self.faces[face])); self.faces[face]['edge'] = a; self.faces[new_face]['edge'] = b
        for current in self.cycle(b,lambda e:self.get('next',e)):
            self.set('face',current,new_face)

    def active(self):
        return tuple(sorted({vertex for edge in self.edges for vertex in edge['vert']}))

    def subdivide(self):
        old_ids = self.active(); old_count = len(self.vertices)
        old_ordinals = {ident:i for i,ident in enumerate(old_ids)}
        for i,vertex in enumerate(self.vertices):
            vertex.edge = -1; vertex.old = i
        centers, planes = {}, ({},{})

        def assign(plane, target, kind, references):
            if target in planes[plane]:
                raise ValueError('RSH1 duplicate internal stencil owner')
            planes[plane][target] = (kind,tuple(old_ordinals[r] for r in references))

        for face in self.faces:
            face['last'] = -1
            center = face['center'] = self.add_vertex()
            refs = []
            for edge in self.cycle(face['edge'],lambda e:self.get('next',e)):
                ident = self.get('vert',edge); refs.append(ident); vertex = self.vertices[ident]
                if vertex.index == ident:
                    copied = self.add_vertex(ident)
                    vertex.edge = edge; vertex.old = ident; vertex.index = copied
                    self.vertices[copied].old = ident
            centers[center] = tuple(refs)
            for plane in range(2): assign(plane,center,1,refs)
        for ident in range(old_count):
            vertex = self.vertices[ident]
            if vertex.index == ident or vertex.edge == -1:
                continue
            refs, crease, degree = [ident], 0, 0
            for edge in self.cycle(vertex.edge,self.next_vertex):
                refs.append(self.get('vert',edge^1)); refs.extend(centers[self.faces[self.get('face',edge)]['center']])
                if self.get('vert',edge) == ident: crease |= self.edges[edge//2]['crease']
                degree += 1
            if degree not in (3,4): raise ValueError('RSH1 internal valence')
            assign(0,vertex.index,degree-1,refs)
            assign(1,vertex.index,5 if crease else degree-1,(ident,) if crease else refs)
        edge_count = len(self.edges)
        for edge in range(0,2*edge_count,2):
            a,b = self.split_bridge(self.next_vertex(edge^1),self.previous_vertex(edge^1),self.add_vertex())
            a0 = self.vertices[self.get('vert',edge)].old
            a1 = self.vertices[self.get('vert',self.get('next',self.get('next',edge)))].old
            b0 = self.vertices[self.get('vert',self.get('prev',edge^1))].old
            b1 = self.vertices[self.get('vert',self.get('next',edge^1))].old
            f0,f1 = self.get('face',edge),self.get('face',edge^1)
            refs = (*centers[self.faces[f0]['center']],*centers[self.faces[f1]['center']])
            crease = self.edges[edge//2]['crease']
            for target,ends in ((a,(a0,a1)),(b,(b0,b1)))[:1+bool(crease)]:
                assign(0,target,4,(*ends,*refs))
                assign(1,target,6 if crease else 4,ends if crease else (*ends,*refs))
            self.faces[f0]['last'] = edge; self.faces[f1]['last'] = self.get('prev',edge^1)
        face_count = len(self.faces)
        for i in range(face_count):
            face = self.faces[i]; start = face['last']; selected = []
            edge = start
            for _ in range(4):
                edge = self.get('next',edge); selected.append(edge); edge = self.get('next',edge)
            if edge != start: raise ValueError('RSH1 internal selected quad')
            self.split_bridge(self.next_vertex(selected[0]),selected[0],face['center'])
            for edge in selected[1:]:
                previous = edge
                for _ in range(3): previous = self.get('prev',previous)
                self.split_face(previous,edge)
        for i,vertex in enumerate(self.vertices):
            if vertex.index == i:
                vertex.first = self.vertices[vertex.first].index
                vertex.next = self.vertices[vertex.next].index
            else:
                vertex.first = vertex.next = i
        for edge in self.edges:
            edge['vert'] = [self.vertices[ident].index for ident in edge['vert']]
        for i,vertex in enumerate(self.vertices): vertex.index = i
        ids = self.active()
        if any(set(plane) != set(ids) for plane in planes): raise ValueError('RSH1 incomplete internal stencil set')
        return len(old_ids),ids,len({self.vertices[i].first for i in ids}),tuple(tuple(plane[i] for i in ids) for plane in planes)


@dataclass(frozen=True)
class Level:
    previous: int
    aliases: tuple
    groups: int
    position: tuple
    uv: tuple


@dataclass(frozen=True)
class Topology:
    levels: tuple
    faces: tuple

    @property
    def aliases(self):
        return len(self.levels[-1].aliases)

    @property
    def triangles(self):
        return 2*len(self.faces)

    def program_words(self):
        directory,rows = [],[]
        for i,level in enumerate(self.levels,1):
            count = len(level.aliases)
            directory.extend((i,level.previous,count,level.groups,len(rows),len(rows)+count,count,0))
            rows.extend((*level.position,*level.uv))
        words = tuple(v for kind,refs in rows for v in (kind,len(refs),*refs,*(0,)*(21-len(refs)),0))
        return (*directory,*words,*(v for face in self.faces for v in face))


@lru_cache(maxsize=3)
def topology(levels):
    _uint(levels,1,3,'levels')
    mesh,steps = _Topology(),[]
    for level in range(1,levels+1):
        previous,ids,groups,planes = mesh.subdivide()
        n = 1 << level
        if (len(ids),groups,len(mesh.faces)) != (6*(n+1)**2,6*n*n+2,6*n*n):
            raise ValueError('RSH1 internal canonical incidence')
        steps.append(Level(previous,ids,groups,*planes))
    ordinals = {raw:i for i,raw in enumerate(steps[-1].aliases)}
    faces = []
    for face in mesh.faces:
        aliases = tuple(ordinals[mesh.get('vert',e)] for e in mesh.cycle(face['edge'],lambda e:mesh.get('next',e)))
        if len(aliases) != 4: raise ValueError('RSH1 internal canonical face')
        faces.append(tuple(aliases[i] for i in (1,0,3,2)))
    return Topology(tuple(steps),tuple(faces))


def _evaluate(kind, values):
    add = lambda a,b:f32(a+b)
    mul = lambda a,b:f32(a*b)
    def face(row):
        result = 0.0
        for x in row: result = add(result,x)
        return mul(result,.25)
    if kind == 1: return face(values)
    if kind in (2,3):
        k = 6 if kind == 2 else 8
        w1,w2 = f32(4/(k*k)),f32(1-f32(4/k))
        result = mul(values[0],w2)
        for j in range(1,len(values),5):
            result = add(result,mul(values[j],w1))
            result = add(result,mul(face(values[j+1:j+5]),w1))
        return result
    if kind == 4: return add(mul(add(*values[:2]),.25),mul(add(face(values[2:6]),face(values[6:])),.25))
    if kind == 5: return values[0]
    if kind == 6: return mul(add(*values),.5)
    raise ValueError('RSH1 unknown stencil kind')


@lru_cache(maxsize=3)
def evaluate(levels):
    positions = tuple(tuple(value(word) for word in seed[:3]) for seed in SEED_WORDS)
    uv = tuple(tuple(value(word) for word in seed[3:]) for seed in SEED_WORDS)
    for level in topology(levels).levels:
        planes = []
        for before,rows in ((positions,level.position),(uv,level.uv)):
            planes.append(tuple(tuple(_evaluate(kind,component) for component in zip(*(before[r] for r in refs),strict=True))
                                for kind,refs in rows))
        positions,uv = planes
    return positions,uv


def scale_words(scales):
    if type(scales) not in (tuple,list) or len(scales) != 2 or any(type(x) not in (int,float) for x in scales):
        raise ValueError('RSH1 two ordered positive scale controls')
    if scales[0] not in tuple(2**i for i in range(10)) or not 1 <= scales[1] <= 64 or not math.isfinite(scales[1]):
        raise ValueError('RSH1 first scale power of two 1..512 and second scale 1..64 required')
    try: first,second = map(f32,scales)
    except (OverflowError,struct.error): raise ValueError('RSH1 finite binary32 scales') from None
    if first not in tuple(2**i for i in range(10)) or not math.isfinite(second) or not 1 <= second <= 64:
        raise ValueError('RSH1 first scale power of two 1..512 and second scale 1..64 required')
    return bits(first),bits(second)


def payload(levels, material, scales, owner, ordinal):
    shape = topology(levels)
    _uint(material,0,65535,'material'); _uint(owner,1,0xffffffff,'owner'); _uint(ordinal,0,3,'ordinal')
    scales = scale_words(scales)
    level_at,stencil_at = HEADER_WORDS,HEADER_WORDS+LEVEL_WORDS*levels
    face_at = stencil_at+ROW_WORDS*sum(2*len(step.aliases) for step in shape.levels)
    total = face_at+4*len(shape.faces)
    words = (MAGIC,VERSION,owner,ordinal,levels,material,0,FLAGS,*scales,level_at,stencil_at,face_at,total,0,0,
             *shape.program_words())
    if len(words) != total or 4*total > MAX_BYTES: raise ValueError('RSH1 canonical packet capacity')
    return struct.pack('<'+'I'*len(words),*words)


def decode_payload(raw):
    if not HEADER_WORDS*4 <= len(raw) <= MAX_BYTES or len(raw)%4:
        raise ValueError('RSH1 byte capacity')
    words = struct.unpack('<'+'I'*(len(raw)//4),raw); h = words[:16]
    if (h[0],h[1],h[6],h[7],h[13],h[14],h[15]) != (MAGIC,VERSION,0,FLAGS,len(words),0,0):
        raise ValueError('RSH1 typed header, flags or exact length')
    # Validate controls before topology generation, allocation or indexed reads.
    _uint(h[4],1,3,'levels'); _uint(h[5],0,65535,'material'); _uint(h[2],1,0xffffffff,'owner'); _uint(h[3],0,3,'ordinal')
    scales = tuple(value(w) for w in h[8:10])
    if scale_words(scales) != h[8:10] or payload(h[4],h[5],scales,h[2],h[3]) != raw:
        raise ValueError('RSH1 noncanonical directory, ordered stencil or face fan')
    return h
