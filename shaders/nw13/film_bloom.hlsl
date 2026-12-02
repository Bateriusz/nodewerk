// Optional film display post. All intermediate addresses are between two
// disjoint dword planes after the canonical RGBA32F output image.
/* FILM_BLOOM_LAYOUT */
cbuffer FilmBloomClock : register(b0) { uint presentationTick; }
RWByteAddressBuffer outputImage : register(u0);
/* FILM_BLOOM_SELECTOR */
/* FILM_BLOOM_TITLES */

static const uint PixelMask = 255u;
static const uint InvalidBit = 256u;
static const uint FractionArea = 65536u;

uint halfAddress(int2 p,uint plane) {
    p=clamp(p,int2(0,0),int2(BLOOM_WIDTH-1,BLOOM_HEIGHT-1));
    return plane+4u*(uint(p.x)+uint(p.y)*BLOOM_WIDTH);
}

uint fullAddress(uint2 p) {
    return 16u*(p.x+p.y*FRAME_WIDTH);
}

bool invalidPixel(float4 v) {
    return v.w<0.0 || !all(isfinite(v));
}

// Return the unrounded bilinear numerator in units of 1/65536,
// plus independent status from every nonzero contributing tap.
uint2 halfSample(int2 q,uint plane) {
    int2 at=q>>8;
    uint2 frac=uint2(q-at*256);
    uint2 outValue=0;
    [unroll] for (uint j=0;j<2;++j) {
        uint y=j==0u?256u-frac.y:frac.y;
        [unroll] for (uint i=0;i<2;++i) {
            uint w=y*(i==0u?256u-frac.x:frac.x);
            if(w!=0u) {
                uint signal=outputImage.Load(halfAddress(at+int2(i,j),plane));
                outValue.x+=(signal&PixelMask)*w;
                outValue.y|=signal&InvalidBit;
            }
        }
    }
    return outValue;
}

/* FILM_BLOOM_KERNEL */

[numthreads(8,8,1)]
void FILM_BLOOM_ENTRY(uint3 lane:SV_DispatchThreadID) {
    uint t=min(presentationTick,(uint)FILM_DURATION_TICKS);
    BloomConfig optics=filmBloomConfig(t);
    if(optics.active==0u)return;
    uint2 xy=lane.xy;
    /* FILM_BLOOM_BODY */
}
