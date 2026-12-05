"""NW-23 exact-hit inline RayQuery lowering; Common source stays unchanged.

A scoped finite-domain proof permits candidate-bin pruning for partition
cuts. The original slab/plane/mask/tie math is always authoritative.
"""
from __future__ import annotations

from math import atan2

from nw21_partition import one

FINE_MAX_PLANES = 4096


def fine_partition_eligible(part):
    # The static cut AS is queried with the existing replica-local ray;
    # neither its tables nor its work arrays are indexed by replica count.
    # The original admitted renderer already bounds that outer loop.
    return (part is not None and 1<=len(part.planes)<=FINE_MAX_PLANES
            and not any(0<abs(normal)<2**-40 for plane in part.planes for normal in plane[:3]))


def dot(a,b):
    return sum(x*y for x,y in zip(a,b,strict=True))


def cross(a,b):
    return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])


def _distance(plane,p):
    return dot(plane[:3],p)+plane[3]


def _lerp(a,b,t):
    return tuple(x+t*(y-x) for x,y in zip(a,b,strict=True))


QUERY = """bool nw23RayValid(float3 o,float3 d,float a,float b) {
    return all(isfinite(o)) && all(isfinite(d)) && any(d!=0) &&
           isfinite(a) && isfinite(b) && a>=0 && a<b;
}
RayDesc nw23Ray(float3 o,float3 d,float a,float b) {
    RayDesc r;r.Origin=o;r.Direction=d;r.TMin=a;r.TMax=b;return r;
}
uint nw23ObjectMask(float3 o,float3 d,float a,float b) {
    if(!nw23RayValid(o,d,a,b))return 0u;
    uint mask=0u;
    RayQuery<RAY_FLAG_FORCE_NON_OPAQUE | RAY_FLAG_SKIP_TRIANGLES> query;
    query.TraceRayInline(objectBounds,RAY_FLAG_NONE,0xff,nw23Ray(o,d,a,b));
    [loop] while(query.Proceed()){
        uint index=query.CandidatePrimitiveIndex();
        if(index<min(OBJECT_COUNT,32u))mask|=(1u<<index);
    }
    return mask;
}
"""

LAYER_ENVELOPE = """// Only prove a ray miss with the unchanged local transform. An AS miss
// alone is never permission to omit a layer or change compositing order.
bool nw23LayerMayIntersect(float3 o,float3 d,float a,float b,float3 h) {
    if(!nw23RayValid(o,d,a,b))return true;
    precise float3 q=o+a*d,p=o+b*d;
    float3 error=(abs(o)+max(abs(a*d),abs(b*d))+h+1.0)*0.0000152587890625;
    if(!all(isfinite(q)) || !all(isfinite(p)) || !all(isfinite(error)))return true;
    return !any(min(q,p)>h+error) && !any(max(q,p)<-h-error);
}
"""

def replace_trace(source):
    """Preserve the emitted Common source; independently specialize ray entries."""
    if 'RaytracingAccelerationStructure objectBounds : register(t1);' not in source:
        raise ValueError("whole-film root does not supply the inline t1 binding")
    # Delete the legacy singleton inline body, then enable only the common
    # t1 decl. The baseline swept/refitted tree remains the exact authority.
    start=source.index('bool trace(FILM_OBJECT_PARAM')
    q=source.index('#ifdef INLINE_RAY',start)
    e=source.index('#else',q)
    stop=source.index('\n#endif',e)
    # The Common loop additionally has a nested FILM_CACHE_BVH conditional.
    nested=source.index('#if FILM_CACHE_BVH',e)
    if stop< nested:
        raise ValueError("unexpected whole-film trace source")
    stop=source.index('\n#endif',stop+len('\n#endif'))
    source=source[:q]+source[e+len('#else\n'):stop]+source[stop+len('\n#endif'):]
    trace=source.index('bool trace(FILM_OBJECT_PARAM')
    end=source.index('\n}',trace)
    body=source[trace:end]
    body=one(body,'    uint first=word(40), total=word(20);', '''    uint first=word(40), total=word(20);
    uint hints=nw23ObjectMask(origin,ray,begin,rayEnd);
    if(countbits(hints)==OBJECT_COUNT)hints=0u;
    // Positive candidates first; the original sweep rescues every omitted
    // or uncertain primitive, including NaN/zero/grazing query boundaries.
    [loop] for(uint phase=0u;phase<(hints!=0u?2u:1u);phase++){''')
    old='''        if(leaf!=0xffffffffu && leaf!=ignored &&
           traceObject(FILM_OBJECT(leaf),leaf,origin,ray,begin,rayEnd,hit) && occlusion)return true;
        ++node;
    }'''
    new='''        if(leaf!=0xffffffffu && leaf!=ignored){
            const bool positive=hints!=0u && leaf<32u && (hints&(1u<<(leaf&31u)))!=0u;
            if((hints==0u || positive==(phase==0u)) &&
               traceObject(FILM_OBJECT(leaf),leaf,origin,ray,begin,rayEnd,hit) && occlusion)return true;
        }
        ++node;
    }
    }'''
    source=source[:trace]+one(body,old,new)+source[end:]
    if 'id<SURFACE_LAYER_OBJECTS;id++' in source:
        member=source.index('id<SURFACE_LAYER_OBJECTS;id++')
        first=source.rindex('float3 direct(',0,member)
        last=source.index('\n}',member)
        layer=source[first:last]
        layer=one(layer,'    float3 accumulated=0;', '''    float3 accumulated=0;
    uint layerHints=nw23ObjectMask(camera.eye,ray,nearZ,farZ);''')
        layer=one(layer,'        [loop] for(uint j=0;j<s.count;j++){',
                  '''        if((id>=32u || (layerHints&(1u<<(id&31u)))==0u) && !nw23LayerMayIntersect(o,d,nearZ,farZ,s.halfSize))continue;
        [loop] for(uint j=0;j<s.count;j++){''')
        source=source[:first]+layer+source[last:]
    pos=source.index('bool traceObject(')
    source=source[:pos]+QUERY+LAYER_ENVELOPE+source[pos:]
    return '#define INLINE_RAY 1\n'+source


def _clip_convex(faces, normal, offset, relax):
    """Clip a convex hull with a closed, slightly enlarged half space."""
    if not faces:
        return ()
    out=[];cap=[]
    for face in faces:
        kept=[];before=face[-1]
        a=dot(normal,before)+offset+relax
        for after in face:
            b=dot(normal,after)+offset+relax
            if (a<0)!=(b<0):
                p=_lerp(before,after,a/(a-b));cap.append(p);kept.append(p)
            if b>=0:kept.append(after)
            before,a=after,b
        if len(kept)>=3:out.append(tuple(kept))
    if len(cap)>=3:
        center=tuple(sum(p[i] for p in cap)/len(cap) for i in range(3))
        axis=min(range(3),key=lambda i:abs(normal[i]))
        u=cross(normal,tuple(float(i==axis) for i in range(3)));v=cross(normal,u)
        cap.sort(key=lambda t:atan2(dot(tuple(a-b for a,b in zip(t,center,strict=True)),v),
                                    dot(tuple(a-b for a,b in zip(t,center,strict=True)),u)))
        out.append(tuple(cap))
    return tuple(out)


def fine_cut_boxes(part):
    """Tight AABB per logically possible authored plane event, never a face substitute.

    Each actual cut is a thin closed slab in the convex ancestor hull.
    Relax constraints before construction, then pad final boxes outwards
    again before serializing float32. An uncertain empty hull emits the
    full replica box rather than relying on a double-precision empty test.
    """
    if not fine_partition_eligible(part):
        return (),()
    scale=max(1.,*part.half)
    slack=scale*2**-9
    outer=scale*2**-15
    extent=tuple(h+slack for h in part.half)
    cube_faces=[]
    for i in range(3):
        at=[j for j in range(3) if j!=i]
        for side in (-1,1):
            face=[]
            for a,b in ((-1,-1),(-1,1),(1,1),(1,-1)):
                v=[0.,0.,0.];v[i]=side*extent[i]
                v[at[0]]=a*extent[at[0]];v[at[1]]=b*extent[at[1]]
                face.append(tuple(v))
            cube_faces.append(tuple(face))
    whole=tuple(-h-outer for h in extent)+tuple(h+outer for h in extent)
    boxes=[None]*len(part.planes);parent=[0xffff]*len(part.planes)
    last=list(range(len(parent)));pending=[(0,tuple(cube_faces))]
    while pending:
        i,hull=pending.pop()
        *normal,offset,neg,pos=part.planes[i]
        plus=_clip_convex(hull,normal,offset,slack)
        negative_normal=tuple(-v for v in normal)
        minus=_clip_convex(hull,negative_normal,-offset,slack)
        cut=_clip_convex(plus,negative_normal,-offset,slack)
        vertices=tuple(v for f in cut for v in f)
        boxes[i]=whole if not vertices else (tuple(min(p[a] for p in vertices)-outer for a in range(3))+
                                             tuple(max(p[a] for p in vertices)+outer for a in range(3)))
        for side,child in enumerate((neg,pos)):
            if child>=0:
                parent[child]=2*i+side
                pending.append((child,plus if side else minus))
    for i in range(len(parent)-1,-1,-1):
        for child in part.planes[i][-2:]:
            if child>=0:
                last[i]=max(last[i],last[child])
    return tuple(boxes),tuple((hi<<16)|low for hi,low in zip(last,parent,strict=True))


FINE_HLSL = """ByteAddressBuffer nw23Parents : register(t2);
#define NW23_CUT_SHIFT 3u
#define NW23_CUT_WORDS ((PARTITION_COUNT+255u)/256u)
bool nw23ProofDomain(float3 o,float3 d,float a,float b) {
    if(!nw23RayValid(o,d,a,b))return false;
    const float limit=max(1.0,max(partitionHalf.x,max(partitionHalf.y,partitionHalf.z)))*32.0;
    // Avoid the unordered zero/denormal quotient case. The admitted cut
    // normal components and nonzero local direction components are >=2^-40.
    // Products stay >=2^-80, so an exact nonzero rounded cancellation in
    // the three-term rate remains far above the binary32 subnormal range.
    [unroll] for(uint i=0u;i<3u;++i)
        if(d[i]!=0.0 && abs(d[i])<0.0000000000009094947017729282)return false;
    return all(abs(o)<=limit) && all(abs(d)<=limit) && all(abs(d)*max(abs(a),abs(b))<=limit);
}

// On this finite soft-bounded domain, the relaxed per-cut AABBs include
// the roundoff of each original closed ancestor slab and plane test. Ray
// interval padding is for AS discovery only. No driver T or proxy shading
// participates in any winning event. Out-of-domain rays use the full BSP.
void nw23CutBins(float3 o,float3 d,float a,float b,out uint words[NW23_CUT_WORDS]){
    [unroll] for(uint j=0u;j<NW23_CUT_WORDS;++j)words[j]=0u;
    const float pad=(max(abs(a),abs(b))+1.0)*0.00006103515625;
    RayQuery<RAY_FLAG_FORCE_NON_OPAQUE | RAY_FLAG_SKIP_TRIANGLES> query;
    query.TraceRayInline(objectBounds,RAY_FLAG_NONE,0xff,nw23Ray(o,d,max(0,a-pad),b+pad));
    [loop] while(query.Proceed()){
        const uint primitive=query.CandidatePrimitiveIndex();
        if(primitive>=OBJECT_COUNT && primitive<OBJECT_COUNT+PARTITION_COUNT){
            const uint bin=(primitive-OBJECT_COUNT)>>NW23_CUT_SHIFT;
            words[bin>>5u]|=1u<<(bin&31u);
        }
    }
}

bool nw23AnyCut(uint node,uint words[NW23_CUT_WORDS]){
    const uint last=nw23Parents.Load(4u*node)>>16u;
    if(last<node || last>=PARTITION_COUNT)return true;
    const uint a=node>>NW23_CUT_SHIFT,b=last>>NW23_CUT_SHIFT;
    const uint wa=a>>5u,wb=b>>5u;
    const uint left=0xffffffffu<<(a&31u),right=0xffffffffu>>(31u-(b&31u));
    if(wa==wb)return (words[wa]&left&right)!=0u;
    if((words[wa]&left)!=0u || (words[wb]&right)!=0u)return true;
    [loop] for(uint i=wa+1u;i<wb;++i)if(words[i]!=0u)return true;
    return false;
}
"""


def specialize_fine_trace(source,part,parents):
    """Use spatial cut bins to prune only the original deterministic BSP."""
    result=replace_trace(source)
    if not parents:
        return result
    assert len(parents)==len(part.planes)
    result=one(result,'uint hints=nw23ObjectMask(origin,ray,begin,rayEnd);','uint hints=0u;')
    beg=result.index('bool tracePartition(')
    stop=result.index('bool traceObject(',beg)
    part_source=result[beg:stop]
    qbeg=part_source.index('bool nw23RayValid(')
    before,query=part_source[:qbeg],part_source[qbeg:]
    before=one(before,'        int todo[PARTITION_STACK];float lows[PARTITION_STACK],highs[PARTITION_STACK];',
               """        const float candidateEnd=min(high,hit.distance);
        const bool qualified=nw23ProofDomain(o,d,low,candidateEnd);
        uint cutBins[NW23_CUT_WORDS];
        if(qualified)nw23CutBins(o,d,low,candidateEnd,cutBins);
        int todo[PARTITION_STACK];float lows[PARTITION_STACK],highs[PARTITION_STACK];""")
    before=one(before,'            if(uint(node)>=PARTITION_COUNT)return false;',
               """            if(uint(node)>=PARTITION_COUNT)return false;
            if(qualified && !nw23AnyCut(uint(node),cutBins))continue;""")
    return result[:beg]+query+FINE_HLSL+before+result[stop:]
