// Centred 17-phase lattice in internal pixel coordinates (right/down).
// Phase is presentation time, not UI call count or a process-global sequence:
// random access and the independent authored-history predecessor are reproducible.
float2 nw17Jitter(uint tick) {
    uint n=(tick/400u)%17u;
    return float2(int((7u*n+8u)%17u)-8,int((11u*n+8u)%17u)-8)/17.0;
}
