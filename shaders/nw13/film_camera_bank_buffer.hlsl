#ifndef NW13_FILM_CAMERA_BANK_BUFFER_HLSL
#define NW13_FILM_CAMERA_BANK_BUFFER_HLSL

// The caller binds the independently validated particle-free NFS1 v5 scene to
// the ordinary R32_UINT scene SRV. word() addresses that SRV in bytes. Use the
// stock camera selector's actual incoming shot ordinal and clamped local
// presentation tick, never a camera/window lookup invented for bank or actionAt.
uint bankTablePhaseAt(uint shotIndex, uint localTick) {
    uint tail = word(112u) + 4u * word(116u);
    uint trackBase = tail + 16u;
    uint trackCount = word(tail + 4u);
    uint lo = 0u, hi = trackCount;
    [loop] while (lo < hi) {
        uint mid = lo + (hi - lo) / 2u;
        uint slot = trackBase + 12u * mid;
        if (word(slot) < shotIndex) lo = mid + 1u;
        else hi = mid;
    }
    // Scalar logical operators need not short-circuit in HLSL. Guard loads
    // explicitly: a missing higher shot must not read the key section as a track.
    if (lo == trackCount) return 0u;
    uint row = trackBase + 12u * lo;
    if (word(row) != shotIndex) return 0u;

    uint first = word(row + 4u);
    uint keyCount = word(row + 8u);
    uint keyBase = trackBase + 12u * trackCount + 8u * first;
    lo = 0u;
    hi = keyCount;
    [loop] while (lo < hi) {
        uint mid = lo + (hi - lo) / 2u;
        if (word(keyBase + 8u * mid) < localTick) lo = mid + 1u;
        else hi = mid;
    }
    if (lo == 0u) return word(keyBase + 4u);
    if (lo == keyCount) return word(keyBase + 8u * (keyCount - 1u) + 4u);
    uint right = keyBase + 8u * lo;
    return bankSegmentPhase(localTick, word(right - 8u), word(right),
                            word(right - 4u), word(right + 4u));
}

#endif
