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



# Diagnostic 15 qualified exactly these UHD cut/kernel pairs. Other
# resolutions and edited source retain their existing near-first behavior.
# Values are ordinal, resource, shader, then the original near-first HLSL
# and packed-scene SHA-256s. The NWP production gate checks final DXIL.
PHYSICAL_STACK = {
    'c_pre_d': (5, 21, 71, '8936f02e28fc6f83876aec890df0a4db1e72d186333e5411e21dc922c38f9568',
                '6180fb3d686b2d4d3abaadd4884357c93e82a28689c446d9c6f048a71dfe3c3d'),
    'c_pre_e': (6, 22, 92, '5c66e49c48aa459a2efce05337911f849e82f7b7219dbfc4959b92b422a9e147',
                '20cafe58910d2eecddca2a5a683ebb750e8bcfb3b75cc4c91240f240a2c8cbf6'),
    'c_post_aa': (9, 25, 148, '3a42c2162e413c54821ee57ae9a540f3834b0246641922e2443967b00c5974ba',
                  'cc52f17a994f976b3312a4bf8f50e85de8a091a5fb928b2512b1bbb18f32c1f5'),
    'c_post_ab': (10, 26, 169, 'ef3b87f25f804f69337968885451485b156ef91dab2396f2e8b364974d7e6e48',
                  '3a369ae3a804b39c1e61cb0bd7e8403a4812ec6c0bc72afa5fc57b7b0a262381'),
}


OLD_ROOT="""        todo[0]=0;lows[0]=low;highs[0]=high;uint pending=1u;
        // A validated forward single-parent tree visits each record at
        // most once per tile. The frame budget charges that whole bound.
        [loop] for(uint work=0u;work<PARTITION_COUNT && pending>0u;work++){
            --pending;int node=todo[pending];float a=lows[pending],b=highs[pending];
"""
TAIL_ROOT="""        uint pending=0u;
        int next=0;float nextA=low,nextB=high;
        // Keep the child that the existing LIFO loop would pop next in
        // current state. Only a far sibling still awaiting a near subtree
        // needs a stack slot. The same bounded visit loop is authoritative.
        [loop] for(uint work=0u;work<PARTITION_COUNT && (next>=0 || pending>0u);work++){
            if(next<0){--pending;next=todo[pending];nextA=lows[pending];nextB=highs[pending];}
            int node=next;float a=nextA,b=nextB;next=-1;
"""
OLD_LINK="""            if(links.y>=0){todo[pending]=links.y;lows[pending]=ca;highs[pending]=b;pending++;}
            if(links.x>=0){todo[pending]=links.x;lows[pending]=a;highs[pending]=cb;pending++;}
"""
TAIL_LINK="""            if(links.x>=0){
                if(links.y>=0){todo[pending]=links.y;lows[pending]=ca;highs[pending]=b;pending++;}
                next=links.x;nextA=a;nextB=cb;
            }else if(links.y>=0){
                next=links.y;nextA=ca;nextB=b;
            }
"""

def stack_tail_source(source):
    start=source.index('bool tracePartition(')
    end=source.index('bool traceObject(',start)
    body=source[start:end]
    body=one(body,OLD_ROOT,TAIL_ROOT)
    body=one(body,OLD_LINK,TAIL_LINK)
    return source[:start]+body+source[end:]
