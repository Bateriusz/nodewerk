"""Source specialization for the four physically measured UHD Cube primaries."""

PARTITION_CLIPS = ('c_pre_d', 'c_pre_e', 'c_post_aa', 'c_post_ab')
# Renderer's order is Y, X, Z. Reflection is already part of tracePartition's
# emitted local ray. Preserve ORIGINAL replica and event IDs for seam ties.
ORDER_ANCHOR = '    [loop] for(uint replica=0u;replica<PARTITION_TILES;replica++){'
CELL_END = 'replica/(partitionRepeats.x*partitionRepeats.y));'

def one(s, old, new):
    if s.count(old) != 1:
        raise ValueError(f'expected exactly one probe anchor: {old}')
    return s.replace(old, new)


def near_first_source(src):
    # Enumerate candidate tiles nearer along each local axis first. Slab
    # tests and cut math, closed-interval tests and stable tie rules are
    # literally unchanged, as in the pinned measured diagnostic.
    a = src.index('bool tracePartition(')
    b = src.index('bool traceObject(',a)
    part = src[a:b]
    direction = 'float3(-localRay.x,localRay.yz)' if 'float3 d=float3(-localRay.x,localRay.yz);' in part else 'localRay'
    part = one(part, ORDER_ANCHOR, '    [loop] for(uint order=0u;order<PARTITION_TILES;order++){\n        uint replica=order;')
    part = one(part, CELL_END, CELL_END + '\n        float3 traversalRay='+direction+';\n'
               '        if(traversalRay.x<0)cell.x=partitionRepeats.x-1u-cell.x;\n'
               '        if(traversalRay.y<0)cell.y=partitionRepeats.y-1u-cell.y;\n'
               '        if(traversalRay.z<0)cell.z=partitionRepeats.z-1u-cell.z;\n'
               '        replica=cell.y+partitionRepeats.y*(cell.x+partitionRepeats.x*cell.z);')
    return src[:a]+part+src[b:]
