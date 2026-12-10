"""Portable authoring and validation for oscillator/noise NWAS v4.

NWAS v4 adds a 16-byte canonical container prefix to the accepted NWAB1
wire body. Neither inspection nor production export requires NumPy, FFmpeg or
the source recording. This module validates controls, not sample waveforms.
"""
from pathlib import PurePosixPath
import re
import struct

FORMAT = "nodewerk.experimental-partials"
MANIFEST = "nw20.procedural-trajectory-score"
CHUNK = "nw20.procedural-trajectory-block"
RATE = 48000
TONE_HOP = 960
NOISE_HOP = 240
SLOTS = 48
MAX_TONES = 22
MAX_FRAMES = RATE * 600
MAX_PAYLOAD = 16 * 1024 * 1024
HEADER = struct.Struct("<4sIQ")
BANK_HEADER = struct.Struct("<4s9I")
EDGE = struct.Struct("<HH")
PARTIAL = struct.Struct("<BIHHh")
RESIDUAL = struct.Struct("<HHh")
CHUNK_TICKS = 24 * RATE
MAX_BLOCK_BYTES = 1_500_000


def row_count(frames, hop):
    return (frames+hop-1)//hop+1


def integer(x, lo, hi):
    if type(x) is not int or not lo <= x <= hi:
        raise ValueError(f"invalid trajectory integer (expected {lo}..{hi})")
    return x


def compile_bank(score):
    if (score["format"], score["version"], score["rate"]) != (FORMAT, 1, RATE):
        raise ValueError("unexpected trajectory score")
    frames = integer(score["frames"], 1, MAX_FRAMES)
    if (score["tone_hop"], score["noise_hop"], score["slots"]) != (TONE_HOP, NOISE_HOP, SLOTS):
        raise ValueError("unexpected trajectory grid")
    tones, noise, bands = (score[k] for k in ("tone_keys", "noise_keys", "bands"))
    nt, nn, nb = row_count(frames, TONE_HOP), row_count(frames, NOISE_HOP), len(bands)
    if len(tones) != nt or len(noise) != nn or not 1 <= nb <= 8:
        raise ValueError("invalid trajectory row count")
    result = bytearray(BANK_HEADER.pack(b"NWAB", 1, RATE, frames, TONE_HOP, NOISE_HOP, SLOTS, nb, nt, nn))
    for lo, hi in bands:
        result.extend(EDGE.pack(integer(lo,20,21999),integer(hi,lo+1,22000)))
    for row in tones:
        result.append(integer(len(row),0,MAX_TONES))
        seen = set()
        for slot, hz, left, right, phase in row:
            integer(slot,0,SLOTS-1)
            if slot in seen:
                raise ValueError("duplicate oscillator index")
            seen.add(slot)
            result.extend(PARTIAL.pack(slot,integer(hz,20000,20000000),
                integer(left,0,65535),integer(right,0,65535),integer(phase,-32768,32767)))
    for row in noise:
        if len(row) != nb:
            raise ValueError("invalid residual envelope count")
        for left, right, corr in row:
            result.extend(RESIDUAL.pack(integer(left,0,65535),
                integer(right,0,65535),integer(corr,-32768,32767)))
    return bytes(result)


def inspect_nwas(payload):
    if len(payload) < HEADER.size+BANK_HEADER.size or len(payload) > MAX_PAYLOAD:
        raise ValueError("invalid NWAS v4 payload length")
    magic, version, duration = HEADER.unpack_from(payload)
    bank, bv, rate, frames, th, nh, slots, nb, nt, nn = BANK_HEADER.unpack_from(payload, HEADER.size)
    if (magic, version, bank, bv, rate, th, nh, slots) != (b"NWAS",4,b"NWAB",1,RATE,TONE_HOP,NOISE_HOP,SLOTS):
        raise ValueError("invalid NWAS v4 header")
    if duration != frames or not 1 <= frames <= MAX_FRAMES or not 1 <= nb <= 8:
        raise ValueError("invalid NWAS v4 duration or number of bands")
    offset = HEADER.size+BANK_HEADER.size
    extents = len(payload)-nn*nb*RESIDUAL.size
    if nt != row_count(frames, th) or nn != row_count(frames, nh) or extents < offset+nb*EDGE.size+nt:
        raise ValueError("invalid NWAS v4 row grid or extents")
    for _ in range(nb):
        low, high = EDGE.unpack_from(payload, offset)
        if not 20 <= low < high <= 22000:
            raise ValueError("invalid NWAS v4 filter edges")
        offset += EDGE.size
    previous = peak = 0
    for i in range(nt):
        if offset >= extents:
            raise ValueError("truncated NWAS v4 tone row")
        n = payload[offset]
        offset += 1
        if n > MAX_TONES or offset+n*PARTIAL.size > extents:
            raise ValueError("invalid NWAS v4 tone row length")
        mask = 0
        for _ in range(n):
            slot, freq, _, _, _ = PARTIAL.unpack_from(payload, offset)
            if slot >= SLOTS or mask&(1<<slot) or not 20000 <= freq <= 20000000:
                raise ValueError("invalid NWAS v4 oscillator")
            mask |= 1<<slot
            offset += PARTIAL.size
        if i and (i-1)*th < frames:
            peak = max(peak, (mask|previous).bit_count())
        previous = mask
    if offset != extents:
        raise ValueError("NWAS v4 has extra tone bytes")
    return {"version":4,"duration_ticks":duration,"oscillator_peak":peak,
            "noise_bands":nb,"peak_voices":peak+2*nb}


def chunk_plan(manifest):
    """Dependency names and exact non-overlapping key ranges (one grid origin)."""
    fields = {"format","version","duration_ticks","tick_rate_hz","bank_sha256",
              "bands","blocks","attribution"}
    if set(manifest) != fields or manifest["format"] != MANIFEST or manifest["version"] != 1:
        raise ValueError("invalid procedural trajectory manifest")
    frames = integer(manifest["duration_ticks"],1,MAX_FRAMES)
    if manifest["tick_rate_hz"] != RATE or not re.fullmatch(r"[a-f0-9]{64}",manifest["bank_sha256"]):
        raise ValueError("invalid trajectory sample clock or bank digest")
    names = manifest["blocks"]
    if not isinstance(names,list) or len(names) != (frames+CHUNK_TICKS-1)//CHUNK_TICKS:
        raise ValueError("incomplete trajectory block sequence")
    for i, name in enumerate(names):
        if name != f"sopho-b-control-{i:02d}.json" or PurePosixPath(name).name != name:
            raise ValueError("noncanonical trajectory block name or order")
        begin=i*CHUNK_TICKS
        stop=begin+CHUNK_TICKS
        nt=min(stop//TONE_HOP,row_count(frames,TONE_HOP))
        nn=min(stop//NOISE_HOP,row_count(frames,NOISE_HOP))
        if i+1 == len(names):
            nt,nn=row_count(frames,TONE_HOP),row_count(frames,NOISE_HOP)
        yield name,begin,nt-begin//TONE_HOP,nn-begin//NOISE_HOP


def compile_authored(manifest, read):
    from hashlib import sha256
    frames=manifest["duration_ticks"]
    score={"format":FORMAT,"version":1,"rate":RATE,"frames":frames,
           "tone_hop":TONE_HOP,"noise_hop":NOISE_HOP,"slots":SLOTS,
           "bands":manifest["bands"],"tone_keys":[],"noise_keys":[]}
    for path, begin, nt, nn in chunk_plan(manifest):
        block=read(path,MAX_BLOCK_BYTES)
        if (set(block)!={"format","start_sample","tone_keys","noise_keys"} or block["format"]!=CHUNK
                or type(block["start_sample"]) is not int or block["start_sample"]!=begin
                or not isinstance(block["tone_keys"],list) or not isinstance(block["noise_keys"],list)
                or len(block["tone_keys"])!=nt or len(block["noise_keys"])!=nn):
            raise ValueError(f"invalid trajectory block {path}")
        score["tone_keys"].extend(block["tone_keys"])
        score["noise_keys"].extend(block["noise_keys"])
    bank=compile_bank(score)
    if sha256(bank).hexdigest()!=manifest["bank_sha256"]:
        raise ValueError("trajectory controls do not reproduce the selected bank")
    payload=HEADER.pack(b"NWAS",4,frames)+bank
    inspect_nwas(payload)
    return payload
