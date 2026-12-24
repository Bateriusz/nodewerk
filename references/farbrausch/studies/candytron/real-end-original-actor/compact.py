"""Pinned Farbrausch Candytron Babe source capture; detached authoring only.

Algorithm adapted from GenThree MeshCoder, ReadCompact and RangeCoder at
fr_public 8c8f82c2ae01133370e649bbc05916e7aceecadd.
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
import struct
import numpy as np


def need(condition):
    if not condition:
        raise ValueError("pinned compact actor invariant failed")

M=0xffffffff


class Coder:
    def __init__(self,data,p):
        self.data=data
        self.low=0
        self.range=M
        self.code=int.from_bytes(data[p:p+4],'big')
        self.p=p+4

    def freq(self,t):
        self.range//=t
        val=((self.code-self.low)&M)//self.range
        need(val<t)
        return val

    def advance(self,c,f):
        self.low=(self.low+c*self.range)&M
        self.range=(self.range*f)&M
        while True:
            if (self.low^((self.low+self.range)&M)) >= 1<<24:
                if self.range>=1<<16: break
                self.range=(-self.low)&65535
            self.code=((self.code<<8)+self.data[self.p])&M
            self.p+=1
            self.range=(self.range<<8)&M
            self.low=(self.low<<8)&M

    def plain(self,n):
        v=self.freq(n)
        self.advance(v,1)
        return v

    def gamma(self):
        v=1
        for _ in range(24):
            v=2*v+self.plain(2)
            if not self.plain(2): return v-2
        raise ValueError('gamma length')


class Model:
    def __init__(self,n):
        self.count=[1]*n
        self.total=n

    def decode(self,c):
        v=c.freq(self.total)
        lo=0
        for i,k in enumerate(self.count):
            if v<lo+k:break
            lo+=k
        c.advance(lo,k)
        self.count[i]+=1
        self.total+=1
        if self.total>=65536:
            self.count=[(v+1)//2 for v in self.count]
            self.total=sum(self.count)
        return i


def topology(src,p):
    c=Coder(src,p+2); dv,flag=Model(9),Model(2)
    maxvert=int.from_bytes(src[p:p+2],'little')
    verts=[]; first=[]; faces=[]; active=[]

    def degree():
        d=dv.decode(c)
        return 9+c.gamma() if d==8 else (d+1 if d else 0)

    def mesh_face():
        n=degree()
        if not n:return None
        need(n<=64)
        emit=not flag.decode(c)
        f=[-1]*n
        faces.append((f,emit))
        need(len(faces)<=16384)
        return len(faces)-1

    def match(f,v,w):
        return (f.index(v)+w)%len(f)

    def attach(fid,i,vid,j):
        f=faces[fid][0]
        v=verts[vid]
        need(f[i] in (-1,vid) and v[j] in (-1,fid))
        f[i]=vid;v[j]=fid
        for d in (-1,1):
            other=v[(j+d)%len(v)]
            x=(i-d)%len(f)
            if other!=-1 and f[x]==-1:
                of=faces[other][0]
                f[x]=of[match(of,vid,d)]

    def activate(fid,i):
        n=degree()
        if n:
            need(len(verts)<maxvert and n<=64)
            vid=len(verts); verts.append([-1]*n); active.append(vid)
            first.append(first[c.gamma()] if flag.decode(c) else vid)
            j=0
        else:
            vid=active[c.gamma()];j=c.plain(len(verts[vid]))
        attach(fid,i,vid,j)

    def force(fid,j,d):
        f=faces[fid][0];vid=f[0];i=0
        while True:
            i=(i+d)%len(f)
            old=verts[vid]
            other=old[(j-d)%len(old)]
            vid=f[i]
            if i==0 or other==-1 or vid==-1:return i
            j=match(verts[vid],other,-d)
            attach(fid,i,vid,j)

    while (fid:=mesh_face()) is not None:
        for i in range(len(faces[fid][0])):activate(fid,i)
        while active:
            vi=min(range(len(active)),key=lambda i:verts[active[i]].count(-1))
            vid=active[vi]
            for j in range(len(verts[vid])):
                if verts[vid][j]!=-1:continue
                fid=mesh_face()
                need(fid is not None)
                attach(fid,0,vid,j)
                k=force(fid,j,1)
                i=force(fid,j,-1)
                if k:
                    for m in range(k,i+1):activate(fid,m)
            active[vi]=active[-1];active.pop()
    need(len(verts)==maxvert)
    result=[]
    forward={}
    edge_count=0
    for f,emit in faces:
        if not emit:continue
        ranks=[]
        for j,v in enumerate(f):
            v0,v1=first[f[j-1]],first[v]
            rev=(v1,v0)
            if forward.get(rev):
                eid=forward[rev].pop(0)
                ranks.append(2*eid+1)
            else:
                forward.setdefault((v0,v1),[]).append(edge_count)
                ranks.append(edge_count*2)
                edge_count+=1
        # The last AddEdge updates Face.Edge; each rank belongs to the
        # starting vertex of the corresponding edge (one slot before f[j]).
        result.append((f[-2:]+f[:-2],ranks[-1:]+ranks[:-1]))
    return c.p,first,result,edge_count,len(faces)-len(result)


def rnd(s):
    a=(s*0x343FD+0x269EC3)&M
    b=(a*0x343FD+0x269EC3)&M
    return b,((a<<6)&0xffff0000)|((b>>10)&65535)


def rng_seed(seed):
    ini=((seed*31744)^((seed<<23)&M))&M
    x=(ini*121)&M
    product=x if x<1<<31 else x-(1<<32)
    quotient=(abs(product)//17)*(1 if product>=0 else -1)
    mix=(ini+17*ini+product+quotient)&M
    s=mix
    for i in range(4):s,_=rnd(s^(mix if i else 0))
    return s


def fget(src,p):
    u=int.from_bytes(src[p:p+2],'little')
    return struct.unpack('<f',struct.pack('<I',((u&32768)<<16)|((((u>>10)&31)+112)<<23)|((u&1023)<<13)))[0]


def decode(s,seed):
    key_count,curve_count,bc,mask=struct.unpack_from('<HBBH',s)
    p,first,faces,edges,hidden=topology(s,6)
    count=len(first)
    need((count,len(set(first)),len(faces),edges,hidden)==(954,884,970,1855,12))
    influences=[x+1 for x in s[p:p+count]];p+=count
    need(len(influences)==count and all(x<=4 for x in influences))
    bidx=[]; prev=[0]*4
    for n in influences:
        vals=[]
        for j in range(n):
            prev[j]=(prev[j]+s[p])&255
            p+=1
            need(prev[j]<bc)
            vals.append(prev[j])
        bidx.append(vals)
    weights=[]
    for n in influences:
        q=list(s[p:p+n-1]);p+=n-1
        weights.append([*q,255-sum(q)])
    dims=struct.unpack_from('<6f',s,p);p+=24
    c=Coder(s,p); q=[319,639,191]; model=[Model(v+1) for v in q]; mirror=Model(2)
    rows=[]; accum=[0,0,0]; draws=0
    for i,k in enumerate(first):
        if k!=i:
            rows.append(rows[k])
            continue
        if mirror.decode(c):
            j=c.plain(i); x,y,z=rows[j]
            rows.append((-x,y,z))
        else:
            row=[]
            for j in range(3):
                accum[j]=(accum[j]+model[j].decode(c))%(q[j]+1)
                seed,v=rnd(seed);draws+=1
                jitter=(v&0x3fffffff)/0x40000000
                row.append((accum[j]+jitter-.5)*dims[j+3]+dims[j])
            rows.append(tuple(row))
    need(draws==1593)
    p=c.p
    parent=[i-1-x for i,x in enumerate(s[p:p+bc])];p+=bc
    lim=[(fget(s,p+i*4),fget(s,p+i*4+2)) for i in range(9)];p+=36
    base=np.empty((bc,9)); trans=np.empty((bc,9))
    for j,(lo,hi) in enumerate(lim):
        for tab in (base,trans):
            tab[:,j]=[x*(hi-lo)/255+lo for x in s[p:p+bc]];p+=bc
    axes=s[p:p+curve_count];p+=curve_count
    owners=[]; owner=0
    for v in s[p:p+curve_count]:
        owner=(owner+v)&255;owners.append(owner)
    p+=curve_count
    quants=[15,31,63,127,255]
    model=[Model(q*2+2) for q in quants]
    c=Coder(s,p+4*curve_count)
    for i,(axis,own) in enumerate(zip(axes,owners,strict=True)):
        lo,mag=fget(s,p),fget(s,p+2);p+=4
        bucket=max(j for j,x in enumerate((0,.016,.03,.06,.10)) if mag>=x)
        k=0;qs=quants[bucket]
        keys=[lo]
        for j in range(1,key_count):
            k+=model[bucket].decode(c)
            k=(k|~qs) if (k&(qs+1)) else (k&qs)
            keys.append(k*mag/qs+lo)
        trans[own,axis]=keys[3]
    need((key_count,curve_count,bc)==(40,165,89))
    need(s[c.p:]==b'ryg')
    return rows,first,faces,base,trans,parent,bidx,weights
