"""Portable structural negatives, not a substitute for the sealed Linux/Windows gate."""
import hashlib
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))
import solid_surface_shader_verify as proof
import raster_shader_verify as raster_proof


def mock_parts():
    # Parser-only, NOT retail signed nor a usable DXIL module. Normal
    # IDxcValidator must be run independently on both real programs in verdict.
    bc = b"BC\xc0\xde" + struct.pack("<I", 33) + bytes(8)
    dxil = struct.pack("<II4sIII", 0x50060, 10, b"DXIL", 0x100, 16, len(bc)) + bc
    return list(zip(proof.PARTS, (bytes(8), bytes(8), bytes(8), struct.pack("<I", 24) + bytes(24),
                                  bytes(4) + hashlib.md5(bc, usedforsecurity=False).digest(), dxil), strict=True))


def raw(parts):
    body = bytearray()
    offsets = []
    start = 32 + 4 * len(parts)
    for name, payload in parts:
        offsets.append(start + len(body))
        body.extend(struct.pack("<4sI", name, len(payload)) + payload)
    return (b"DXBC" + bytes(range(16)) + struct.pack("<3I", 1, start + len(body), len(parts)) +
            struct.pack(f"<{len(parts)}I", *offsets) + body)


def dump(role, digest):
    return (b"; shader hash: " + digest + b"\n; NumThreads=(8,8,1)\ndefine void @CSMain() {\n"
            b"  ret void\n}\n!llvm.ident = !{!1}\n!1 = !{!\"" + proof.IDENT[role] +
            b"\"}\n!10 = !{void ()* @CSMain, !\"CSMain\", null, !11, !12}\n!12 = !{i32 8}\n")


def test_cross_host_rewrites_exactly_the_isolated_compiler_leaf_and_checked_hash():
    digest = b"1" * 32
    other = b"2" * 32
    win = dump("windows", digest)
    linux = dump("linux", other)
    expected = proof._program(win, "windows", digest)
    assert proof._program(linux, "linux", other) == expected
    for original, change in [(b"ret void", b"unreachable"), (b"i32 8", b"i32 4"),
                             (b"!12 = ", b"!12 =  "), (b"; NumThreads=", b"; Note\n; NumThreads=")]:
        assert proof._program(linux.replace(original, change), "linux", other) != expected
    # Even otherwise unknown metadata or ordinary whitespace remains significant.
    assert proof._program(linux + b"!added = !{}\n", "linux", other) != expected


def test_bad_provenance_reused_or_malformed_metadata_and_wrong_entry_are_not_normalized():
    digest = b"9" * 32
    win = dump("windows", digest)
    for bad in (win.replace(proof.IDENT["windows"], proof.IDENT["linux"]),
                win + b"!2 = !{!1}\n", win.replace(b"  ret void", b"  ret void, !test !1"),
                win.replace(b"!{!1}", b"!{!1, !1}"), win + b"!llvm.ident = !{!1}\n",
                win.replace(b"!1 = !{", b"!1 = distinct !{"), win.replace(digest, b"8" * 32),
                win + b"; shader hash: " + digest, win.replace(b"@CSMain", b"@FilmPrepare"),
                win.replace(b"(8,8,1)", b"(1,1,1)"), win.replace(b"\n!10 =", b"\n!1 =")):
        with pytest.raises(ValueError):
            proof._program(bad, "windows", digest)


def test_container_parts_and_inner_program_are_checked_before_disassembly():
    parts = mock_parts()
    clean = raw(parts)
    got, hash_hex = proof._layout(clean)
    assert got == tuple(p for _, p in parts[:4]) and hash_hex == parts[4][1][4:].hex().encode()
    for data in (raw(parts + [parts[-1]]), raw(parts[:-1]), raw([parts[0], parts[0], *parts[2:]]),
                 raw([parts[0], parts[2], parts[1], *parts[3:]]), raw([*parts[:4], (b"JUNK", bytes(20)), parts[-1]]),
                 raw([*parts[:4], (b"HASH", bytes(20)), parts[-1]]),
                 raw([*parts[:4], (b"HASH", b"\x01" + parts[4][1][1:]), parts[-1]]),
                 clean + b"trailing", clean[:32] + struct.pack("<I", 60) + clean[36:],
                 clean[:36] + clean[32:36] + clean[40:], clean[:-1]):
        with pytest.raises(ValueError):
            proof._layout(data)
    for offset, value in ((0, 0x50061), (4, 9), (12, 0x101), (16, 20), (20, 13)):
        # Nonzero trailing bytes rejected for otherwise admissible short padding.
        dxil = bytearray(parts[-1][1])
        struct.pack_into("<I", dxil, offset, value)
        if offset == 20:
            dxil[-1] = 42
        with pytest.raises(ValueError):
            proof._layout(raw([*parts[:-1], (b"DXIL", bytes(dxil))]))


def test_plain_path_never_provisions_and_pinned_archive_has_no_unverified_override(tmp_path):
    missing = tmp_path / "does-not-exist"
    with proof.SolidSurfaceReplay(archive=missing) as replay:
        assert replay.compile_count == 0 and replay.metrics()["matched_slots"] == 0
        with pytest.raises(ValueError, match="part count"):
            replay.verify(hlsl="unused", slot=0, actual_dxil=b"bad")
        assert replay.temp is None
    tampered = tmp_path / "not-the-pinned-release"
    tampered.write_bytes(b"DXC")
    with pytest.raises(ValueError, match="archive size/digest"):
        proof._install(tmp_path / "empty", tampered)
    assert not (tmp_path / "empty").exists()


def raster_dump(platform,digest,entry,target,group):
    stage=target[:2].encode()
    header=(("; NumThreads=(%d,%d,%d)"%group).encode() if target=="cs_6_0" else
            b"; "+({"vs_6_0":b"Vertex","ps_6_0":b"Pixel"}[target])+b" Shader")
    entry=entry.encode()
    return (b"; shader hash: "+digest+b"\n"+header+b"\ndefine void @"+entry+b"() {\n  ret void\n}\n"
        b"!llvm.ident = !{!1}\n!1 = !{!\""+proof.IDENT[platform]+b"\"}\n"
        b"!dx.shaderModel = !{!2}\n!2 = !{!\""+stage+b"\", i32 6, i32 0}\n"
        b"!dx.entryPoints = !{!3}\n!3 = !{void ()* @"+entry+b", !\""+entry+b"\", null, !4, null}\n"
        b"!4 = !{i32 8}\n")


def test_raster_replay_preserves_all_ir_except_checked_pair_attribution():
    for entry in ("RasterSeedCS","RasterDisplaceCS","RasterArgsCS","RasterOutputCS","RasterVS","RasterPS","FilmCompose"):
        target,group,family=raster_proof.ROLES[entry]
        role=dict(entry=entry,target=target,group=group,family=family)
        win=raster_dump("windows",b"1"*32,entry,target,group)
        linux=raster_dump("linux",b"2"*32,entry,target,group)
        expected=raster_proof.program(win,"windows",b"1"*32,**role)
        assert raster_proof.program(linux,"linux",b"2"*32,**role)==expected
        for before,after in ((b"ret void",b"unreachable"),(b"i32 8",b"i32 4"),
                             (b"!4 = ",b"!4 =  ")):
            assert raster_proof.program(linux.replace(before,after),"linux",b"2"*32,**role)!=expected
        for bad in (win.replace(proof.IDENT["windows"],proof.IDENT["linux"]),
                    win+b"!5 = !{!1}\n",win.replace(b"i32 6, i32 0",b"i32 6, i32 1"),
                    win.replace(b"!dx.entryPoints = !{!3}",b"!dx.entryPoints = !{!3, !3}"),
                    win.replace(b"@"+entry.encode(),b"@UnselectedEntry"),
                    win.replace(b"1"*32,b"3"*32),win+b"!llvm.ident = !{!1}\n"):
            with pytest.raises(ValueError):raster_proof.program(bad,"windows",b"1"*32,**role)
        if target=="cs_6_0":
            with pytest.raises(ValueError,match="thread group"):
                raster_proof.program(win.replace(b"NumThreads=",b"OtherThreads="),"windows",b"1"*32,**role)
        else:
            with pytest.raises(ValueError,match="graphics stage"):
                raster_proof.program(win+b"; NumThreads=(1,1,1)\n","windows",b"1"*32,**role)


def test_raster_replay_rejects_wrong_stage_program_header_and_role_before_tools(tmp_path):
    for entry in ("RasterSeedCS","RasterVS","RasterPS"):
        target,group,family=raster_proof.ROLES[entry]
        parts=mock_parts()
        dxil=bytearray(parts[-1][1]);struct.pack_into("<I",dxil,0,raster_proof.PROGRAM[target])
        parts[-1]=(b"DXIL",bytes(dxil));blob=raw(parts)
        assert raster_proof.layout(blob,target)[0]==tuple(payload for _,payload in parts[:4])
        for wrong in set(raster_proof.PROGRAM)-{target}:
            with pytest.raises(ValueError):raster_proof.layout(blob,wrong)
        for offset,value in ((0,raster_proof.PROGRAM[target]+1),(12,0x101),(16,20)):
            changed=bytearray(dxil);struct.pack_into("<I",changed,offset,value)
            with pytest.raises(ValueError):raster_proof.layout(raw([*parts[:-1],(b"DXIL",changed)]),target)
        with proof.SolidSurfaceReplay(archive=tmp_path/"never-provisioned") as tooling:
            replay=raster_proof.RasterShaderReplay(tooling)
            for role in (dict(entry_point="Unknown",target=target,thread_group=group,family=family),
                         dict(entry_point=entry,target="cs_6_6",thread_group=group,family=family),
                         dict(entry_point=entry,target=target,thread_group=(8,8,2),family=family),
                         dict(entry_point=entry,target=target,thread_group=group,family="compute.nw06.generate")):
                with pytest.raises(ValueError,match="unsupported entry"):
                    replay.verify(hlsl="not compiled",slot=0,actual_dxil=blob,**role)
            assert tooling.temp is None
