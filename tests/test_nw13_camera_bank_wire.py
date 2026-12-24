"""Same-byte BKN1 parser witness, independent of production admission."""
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

import film_camera_bank as bank
import film_camera_bank_wire as wire
import film_scene_table as stock_wire
import nw13_film as film
from test_nw13_camera_bank_driver import ROOT, _actual_scene, _bank, _tracked_graph


@pytest.fixture(scope="module")
def cpp(tmp_path_factory):
    work = tmp_path_factory.mktemp("bank-wire-reader")
    compiler = shutil.which("c++") or shutil.which("clang++") or shutil.which("cl")
    assert compiler, "BKN1 parity requires the existing C++20 toolchain"
    src,exe = work/"main.cpp",work/"bank-wire-reader.exe"
    src.write_text(
        """#include "package/film_camera_bank_wire.h"
#include "package/film_scene_wire.h"
#include <fstream>
#include <iostream>
#include <vector>

int main(int argc, char** argv) {
    if (argc != 2) return 4;
    std::ifstream input(argv[1], std::ios::binary);
    if (!input) return 5;
    std::vector<std::uint8_t> raw;
    for (char c; input.get(c);)
        raw.push_back(static_cast<std::uint8_t>(static_cast<unsigned char>(c)));
    if (!input.eof()) return 6;
    namespace fw = nw::package::filmwire;
    std::cout << (fw::Valid(raw) ? "legacy-ok" : "legacy-reject") << '\\n';
    const auto parsed = fw::BankView::Parse(raw);
    if (!parsed) return 2;
    if (parsed->TrackAt(parsed->TrackCount()) || parsed->KeyAt(parsed->KeyCount()))
        return 7;
    for (std::uint32_t slot=0; slot<parsed->TrackCount(); ++slot) {
        const auto track=parsed->TrackAt(slot);
        if (!track) return 8;
        std::cout << track->shot << ' ' << track->first << ' ' << track->count;
        for (std::uint32_t i=0; i<track->count; ++i) {
            const auto key=parsed->KeyAt(track->first+i);
            if (!key) return 9;
            std::cout << ' ' << key->tick << ' ' << key->phase;
        }
        std::cout << '\\n';
    }
}
""",
        encoding="utf-8",
    )
    inc = ROOT/"src"
    if Path(compiler).stem.lower()=="cl":
        cmd = [compiler,"/nologo","/std:c++20","/W4","/WX",f"/I{inc}",str(src),f"/Fe:{exe}"]
    else:
        cmd = [compiler,"-std=c++20","-O2","-Wall","-Wextra","-Werror","-pedantic",
               f"-I{inc}",str(src),"-o",str(exe)]
    result = subprocess.run(cmd,cwd=work,capture_output=True,text=True,timeout=60)
    assert result.returncode==0, result.stdout+result.stderr

    def check(raw,tracks,legacy=False):
        file = work/"same-bytes.nfs"
        file.write_bytes(raw)
        proc = subprocess.run([str(exe),str(file)],capture_output=True,text=True,timeout=10)
        assert proc.returncode==(0 if tracks is not None else 2), proc.stdout+proc.stderr
        flag,*rows = proc.stdout.splitlines()
        assert flag==("legacy-ok" if legacy else "legacy-reject")
        expected = []
        first = 0
        for shot,track in sorted((tracks or {}).items()):
            expected.append([shot,first,len(track.keys),
                             *(v for key in track.keys for v in (key.tick,key.phase))])
            first += len(track.keys)
        assert [list(map(int,row.split())) for row in rows] == expected
    return check


@pytest.fixture(scope="module")
def case():
    # A real ordinary stock graph, with accepted linear/smooth/duplicate-step
    # camera controls and two banks separated by an intentionally untracked shot.
    graph,root = _tracked_graph("smoothstep")
    scene,settings,_ = _actual_scene(graph,root)
    args,_,_ = film.admit_film(graph,root)
    core = film.packed_scene(scene,args[1],args[2],settings["rendering"]["epsilon"])
    assert stock_wire.validate(core)
    track0 = _bank(0,4000,first=359.,last=1.,body=((1000,360.),))
    track2 = _bank(8000,12000,first=1.,last=359.)
    unordered = {2:track2,0:track0}
    tail = wire.encode_tail(core,unordered)
    # Construct raw v7 for isolated codecs only; the live writers and
    # validators remain v1-6 and must not accept this independent witness.
    raw = core[:4]+struct.pack("<I",wire.BANK_VERSION)+core[8:]+tail
    return core, unordered, raw


def test_exact_stock_core_and_canonical_sparse_roundtrip(case,cpp):
    core,tracks,raw = case
    offset = len(core)
    assert wire._word(raw,112)+4*wire._word(raw,116)==offset
    assert raw[0:4]==b"NFS1" and raw[offset:offset+4]==b"BKN1"
    assert raw[offset:]==(
        struct.pack("<4I",0x314E4B42,2,5,0)+struct.pack("<6I",0,0,3,2,3,2)+
        b"".join(struct.pack("<2I",k.tick,k.phase) for i in (0,2) for k in tracks[i].keys)
    )
    assert wire.encode_tail(core,tracks)==wire.encode_tail(core,dict(sorted(tracks.items())))
    assert list(wire.decode_bank(raw))==[0,2]
    assert wire.decode_bank(raw)==wire.decode_bank(memoryview(raw))==tracks
    assert not stock_wire.validate(raw)
    cpp(raw,tracks)
    cpp(core,None,legacy=True)


def test_reviewed_35_key_size_and_explicit_zero_track(case,cpp):
    core,_,_ = case
    ticks = tuple(i*4000//34 for i in range(35))
    keys = tuple(bank.BankKey(tick,0) for tick in ticks)
    tracks = {0:bank.BankTrack(0,4000,keys)}
    tail = wire.encode_tail(core,tracks)
    assert len(tail)==308
    raw = core[:4]+struct.pack("<I",wire.BANK_VERSION)+core[8:]+tail
    assert wire.decode_bank(raw)==tracks
    cpp(raw,tracks)


def _set(data,offset,value):
    raw = bytearray(data)
    struct.pack_into("<I",raw,offset,value)
    return bytes(raw)


def mutations(core,raw):
    t = len(core)
    k = t+16+24
    return {
        "truncated core":raw[:119],
        "wrong NFS magic":_set(raw,0,0),
        "legacy 1 with tail":_set(raw,4,1),
        "legacy 2 with tail":_set(raw,4,2),
        "legacy 3 with tail":_set(raw,4,3),
        "legacy 4 with tail":_set(raw,4,4),
        "legacy 5 with tail":_set(raw,4,5),
        "legacy 6 with tail":_set(raw,4,6),
        "unknown future version":_set(raw,4,8),
        "emitter count":_set(raw,60,1),
        "velocity count":_set(raw,68,1),
        "activity count":_set(raw,108,1),
        "reference count":_set(raw,116,1),
        "forward or wraparound core end":_set(raw,112,0xffffffff),
        "unaligned core end":_set(raw,112,t-1),
        "wrong shot link":_set(raw,88,wire._word(raw,88)-4),
        "wrong window ownership":_set(raw,76,1),
        "shot count overflow":_set(raw,84,0xffffffff),
        "truncated directory":raw[:t+15],
        "truncated tracks":raw[:t+16+23],
        "trailing bytes":raw+b"\x00"*4,
        "truncated key":raw[:-1],
        "tail magic":_set(raw,t,0),
        "empty bank":_set(raw,t+4,0),
        "track count overflow":_set(raw,t+4,0xffffffff),
        "key count overflow":_set(raw,t+8,0xffffffff),
        "nonzero reserved":_set(raw,t+12,1),
        "nonexistent shot":_set(raw,t+16,3),
        "duplicate or descending shot":_set(raw,t+28,0),
        "aliased first key":_set(raw,t+32,2),
        "skipped first key":_set(raw,t+32,4),
        "single key":_set(raw,t+36,1),
        "unowned terminal key":_set(raw,t+8,6)+struct.pack("<2I",12001,0),
        "mismatched start":_set(raw,k,1),
        "mismatched end":_set(raw,k+16,3999),
        "duplicate tick":_set(raw,k+8,0),
        "phase not canonical":_set(raw,k+4,1<<24),
        "ambiguous packed half turn":_set(raw,k+12,(wire._word(raw,k+4)+bank.HALF_TURN)&bank.PHASE_MASK),
        "out-of-range terminal":_set(raw,k+32,0xffffffff),
    }


def test_real_python_cpp_negative_agreement_before_production_integration(case,cpp):
    core,_,raw = case
    assert len(mutations(core,raw))>=30
    for reason,bad in mutations(core,raw).items():
        with pytest.raises(bank.CameraBankError):
            wire.decode_bank(bad)
        assert not stock_wire.validate(bad), reason
        cpp(bad,None)


def test_writer_keeps_only_the_typed_subset_of_the_real_core(case):
    core,tracks,raw = case
    with pytest.raises(bank.CameraBankError,match="expected NFS version"):
        wire.encode_tail(raw,tracks)
    with pytest.raises(bank.CameraBankError,match="at least one"):
        wire.encode_tail(core,{})
    with pytest.raises(bank.CameraBankError,match="absent stock shot"):
        wire.encode_tail(core,{3:tracks[0]})
    with pytest.raises(bank.CameraBankError,match="anchor the actual stock shot"):
        wire.encode_tail(core,{1:tracks[0]})
    with pytest.raises(bank.CameraBankError,match="no particle"):
        wire.encode_tail(_set(core,60,1),tracks)
