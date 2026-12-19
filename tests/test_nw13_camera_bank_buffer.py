"""Checked BKN1 SRV-address witness. Does not enable bank or execute DXIL."""
from bisect import bisect_left
import json
import re
import shutil
import struct
import subprocess

import film_camera_bank as bank
import film_camera_bank_wire as wire
import film_scene_table as stock_wire
import nw13_film as film
from offline_shader_pack import validate_dxil_container
from test_nw13_camera_bank_driver import ROOT, _bank, _graph, _tracked_graph


SHADERS = ROOT / "shaders/nw13"


def _payload(graph, root, tracks):
    (_, recipes, bounds, scene, settings, _), _, _ = film.admit_film(graph, root)
    core = film.packed_scene(scene, recipes, bounds, settings["rendering"]["epsilon"])
    assert stock_wire.validate(core)
    raw = core[:4] + struct.pack("<I", wire.BANK_VERSION) + core[8:] + wire.encode_tail(core, tracks)
    assert wire.decode_bank(raw) == tracks
    assert not stock_wire.validate(raw)  # Existing runtime remains unchanged.
    return raw


def _access(raw, shot, tick):
    """Trace bounded sparse and key accesses under the existing wire authority."""
    words = []
    tail,_,_ = wire._core(memoryview(raw),wire.BANK_VERSION)
    _,rows,key_count,_ = wire.DIRECTORY.unpack_from(raw,tail)
    track_base = tail + wire.DIRECTORY.size
    key_base = track_base + rows*wire.TRACK.size

    def read(offset):
        assert offset % 4 == 0 and 0 <= offset <= len(raw)-4
        words.append(offset)
        return struct.unpack_from("<I",raw,offset)[0]

    assert tail == read(112)+4*read(116)
    assert rows == read(tail+4)

    def visit(base, count, stride, target, region_end):
        lo,hi = 0,count
        probes = []
        while lo < hi:
            mid = lo + (hi-lo)//2
            off = base+stride*mid
            assert base <= off < region_end <= len(raw)
            probes.append(off)
            if read(off) < target:
                lo = mid+1
            else:
                hi = mid
        assert len(probes) <= count.bit_length()
        return lo

    index = visit(track_base,rows,wire.TRACK.size,shot,key_base)
    if index == rows:
        return 0,words
    row = track_base + wire.TRACK.size*index
    if read(row) != shot:
        return 0,words

    first,count = read(row+4),read(row+8)
    base = key_base + wire.KEY.size*first
    terminal = base + wire.KEY.size*count
    assert 2 <= count <= key_count and terminal <= len(raw)
    index = visit(base,count,wire.KEY.size,tick,terminal)
    if index == 0:
        return read(base+4),words
    if index == count:
        return read(terminal-4),words
    right = base + wire.KEY.size*index
    a = bank.BankKey(read(right-8),read(right-4))
    b = bank.BankKey(read(right),read(right+4))
    assert base <= right-8 and right+4 < terminal
    return bank.BankTrack(a.tick,b.tick,(a,b)).phase_at(tick),words


def test_sparse_ranges_wrap_key_cut_terminal_and_outside_reads():
    graph,root = _tracked_graph("smoothstep")
    tracks = {
        0: _bank(0,4000,359,361,body=((1000,360),)),
        2: _bank(8000,12000,1,-1,body=((8001,0),(11999,359))),
    }
    raw = _payload(graph,root,tracks)
    core_end,_,_ = wire._core(memoryview(raw),wire.BANK_VERSION)
    first_key = core_end + 16 + 12*len(tracks)
    miss_cases = (1,3,0xffffffff)
    for shot in (0,2,*miss_cases):
        track = tracks.get(shot)
        for tick in (0,1,999,1000,1001,3999,4000,4001,7999,8000,8001,8002,
                     11998,11999,12000,12001,0xffffffff-1):
            value,accesses = _access(raw,shot,tick)
            assert value == (track.phase_at(tick) if track else 0)
            if shot in miss_cases:
                assert max(accesses) < first_key  # A miss never loads key data.
    assert _access(raw,0,1000)[0] == 0
    assert _access(raw,2,8000)[0] == bank.q24(1)
    assert _access(raw,2,12000)[0] == bank.q24(-1)


def test_sparse_ordinal_and_key_read_counts_scale_by_real_wire_records():
    graph,root = _graph()
    document = json.loads(root.params["scene"][0])
    common = document["cameras"][0]["shots"][0]
    count = 257
    bounds = [document["duration_ticks"]*i//count for i in range(count+1)]
    document["cameras"][0]["shots"] = [
        dict(common,id=f"bank_test_{i}",start_tick=start,end_tick=end)
        for i,(start,end) in enumerate(zip(bounds,bounds[1:]))
    ]
    root.params["scene"] = [json.dumps(document)]
    tracks = {
        i: _bank(bounds[i],bounds[i+1],0,359,body=((bounds[i]+1,1),(bounds[i+1]-1,360)))
        for i in range(0,count,2)
    }
    raw = _payload(graph,root,tracks)
    sparse = list(tracks)
    for ordinal in range(count+2):
        j = bisect_left(sparse,ordinal)
        expected = tracks.get(ordinal)
        if expected is not None:
            assert sparse[j] == ordinal
            tick = (expected.start_tick+expected.end_tick)//2
        else:
            tick = 0
        value,reads = _access(raw,ordinal,tick)
        assert value == (expected.phase_at(tick) if expected is not None else 0)
        # 3 header words, one row check, two ownership words, bounded binary
        # projections and at most four final key words.
        limit = 3 + len(tracks).bit_length() + 1
        if expected:
            limit += 2+len(expected.keys).bit_length()+4
        assert len(reads) <= limit


def test_bank_buffer_uses_the_stock_r32_uint_srv_and_emits_real_sm60_if_available(tmp_path):
    dxc = shutil.which("dxc")
    if not dxc:
        return  # The same-byte preflight above still runs on portable hosts.
    source = tmp_path / "bank_table_probe.hlsl"
    source.write_text(
        """struct Camera {float3 eye,target,up; float4 lens;};
#include "film_camera_table.hlsl"
#include "film_camera_bank.hlsl"
#include "film_camera_bank_buffer.hlsl"
Buffer<uint> queries : register(t1);
RWBuffer<uint> witnessResult : register(u0);
[numthreads(1,1,1)]
void BankTableProbe(uint3 threadId:SV_DispatchThreadID) {
    uint i=threadId.x;
    uint shot=queries[2u*i], tick=queries[2u*i+1u];
    Camera cam=cameraAt(tick);
    uint phase=bankTablePhaseAt(shot,tick);
    float3 prepared=bankPreparedUp(cam.eye,cam.target,cam.up,phase);
    witnessResult[4u*i]=phase;
    witnessResult[4u*i+1u]=asuint(prepared.x);
    witnessResult[4u*i+2u]=asuint(prepared.y);
    witnessResult[4u*i+3u]=asuint(prepared.z);
}
""",
        encoding="utf-8",
    )
    out, listing = tmp_path/"bank_table.dxil", tmp_path/"bank_table.ll"
    result = subprocess.run(
        [dxc,"-WX","-HV","2021","-T","cs_6_0","-E","BankTableProbe","-I",str(SHADERS),
         "-Fo",str(out),"-Fc",str(listing),str(source)],
        capture_output=True,text=True,timeout=40,
    )
    assert result.returncode == 0, result.stdout+result.stderr
    validate_dxil_container(out.read_bytes())
    ir = listing.read_text(encoding="utf-8")
    assert re.search(r"^;\s*sceneWords\s+texture\s+u32\s+buf\s+T\d+\s+t0\s+1\s*$",ir,re.M)
    assert re.search(r"dx\.op\.unary\.f32\(i32 26,",ir)  # Q24 ties-to-even path is live.
    assert "dx.op.bufferLoad.i32" in ir and ir.count("Rsqrt(") == 3
