"""Optional real-DXC #290 regression. Linux fixture only, not Windows/RTX acceptance.

Run: python tests/offline_rpt5_sealed_linux.py /path/to/official-pinned-Linux-DXC.tar.gz
"""
import argparse
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import time
from zipfile import ZIP_STORED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]

import nw03_compiler as compiler
import nw05_export as exporter
import nw06_raster as raster
import nwp_package as nwp
import nwp_raster_grouped as wire
from raster_shader_verify import RasterShaderReplay
from solid_surface_shader_verify import ARCHIVE_SHA256, SolidSurfaceReplay


def digest(body):
    return sha256(body).hexdigest()


def seal(model, source, shader_id):
    raw = nwp.encode_package(model)
    shader = next(row for row in model.shaders if row.shader_id == shader_id)
    manifest = nwp.canonical_json_bytes({"source_sha256":digest(source), "package_sha256":digest(raw),
        "compiler_fingerprint":model.capability.compiler_fingerprint, "shader":shader_id,
        "shader_sha256":digest(shader.blob)})
    # A fixture carrier tests the actual package/footer/manifest integrity code.
    # It isn't a valid Windows executable and isn't offered to a shipping verifier.
    pe = exporter.embed_package(b"MZ Linux replay fixture only",raw,manifest)
    members = {"source.nwgraph":source, "standalone.nwp":raw, "standalone.exe":pe, "link-manifest.json":manifest}
    custody = nwp.canonical_json_bytes({key:digest(value) for key,value in members.items()})
    out = BytesIO()
    with ZipFile(out,"w",compression=ZIP_STORED) as archive:
        for name,value in {**members,"receipt.json":custody}.items():
            archive.writestr(name,value)
    data = out.getvalue()
    return data, {"size":len(data),"sha256":digest(data)}


def reopen(data, anchor, shader_id, source):
    assert 0 < anchor["size"] == len(data) < 8 * 1024**2 and anchor["sha256"] == digest(data)
    expected = {"source.nwgraph","standalone.nwp","standalone.exe","link-manifest.json"}
    with ZipFile(BytesIO(data)) as archive:
        assert set(archive.namelist()) == expected | {"receipt.json"} and len(archive.namelist()) == 5
        raw = {name:archive.read(name) for name in expected}
        assert json.loads(archive.read("receipt.json")) == {key:digest(value) for key,value in raw.items()}
    manifest = json.loads(raw["link-manifest.json"])
    assert exporter.extract_embedded_package(raw["standalone.exe"]) == (raw["standalone.nwp"],raw["link-manifest.json"])
    assert raw["source.nwgraph"] == source and manifest["source_sha256"] == digest(source)
    model = nwp.decode_package(raw["standalone.nwp"])
    shader = next(row for row in model.shaders if row.shader_id == shader_id)
    assert manifest == {"source_sha256":digest(source), "package_sha256":digest(raw["standalone.nwp"]),
        "compiler_fingerprint":model.capability.compiler_fingerprint, "shader":shader_id,
        "shader_sha256":digest(shader.blob)}
    return model, shader


SOURCE = ROOT / "fixtures/nw06/raster-generated/repeated-box.nwgraph"


def topology_only_source_text(tessellation=(10,10,7), *, linked=False, master_begin=0):
    """Real bounded RPT5 zero-normal level-one source; never an L3 stencil."""
    text = SOURCE.read_text(encoding="utf-8")
    box, rest = text.split("\nnode room_box ",1)
    room, rest = rest.split("\nnode room_digits ",1)
    room = room.replace("  param tessellation 1 2 2\n",
                        "  param tessellation " + " ".join(map(str,tessellation)) + "\n")
    room = room.replace("  param uv_layout cube_faces\n", "  param uv_layout position\n")
    text = box + "\nnode room_box " + room + "\nnode room_digits " + rest
    before, finish = text.split("\nnode room_surface ",1)
    finish = finish.replace("  param iterations 3\n", "  param iterations 1\n",1)
    finish = finish.replace("  param normals smooth_sine\n", "  param normals zero\n",1)
    text = before + "\nnode room_surface " + finish
    if linked:
        text = text.replace("setting nw06_output_height 96\n","setting nw06_output_height 1080\n")
        text = text.replace("setting nw06_output_width 96\n","setting nw06_output_width 1920\n")
    if master_begin:
        # The second independently authored leaf starts at raw local tick 0,
        # while its projection/affine tracks map that tick to master 4800.
        assert linked and master_begin == 4800
        before = r'\"master_begin\":0,\"cut_begin_q16\":0,\"cut_end_q16\":65536'
        after = r'\"master_begin\":4800,\"cut_begin_q16\":65536,\"cut_end_q16\":131072'
        assert text.count(before) == 4
        text = text.replace(before,after)
    return text


def run(archive, *, topology_only=False, topology_zero=False):
    if topology_zero:
        topology_only = True
        text = topology_only_source_text()
        source = text.encode("utf-8")
        document, diagnostics = compiler.parse_graph_text(text,source_name=str(SOURCE))
        assert document is not None and not diagnostics
    else:
        source = SOURCE.read_bytes()
        document = compiler.load_graph(SOURCE)
    leaf = raster.lower_program(document,(96,96))
    import nwp_raster_mesh_topology as topology
    entry = topology.ENTRY if topology_only else wire.STENCIL_ENTRY
    slot, = (row for row in leaf.shaders if row.generated.entry_point == entry)
    code = slot.generated
    if topology_only:
        mutated = code.hlsl.replace("Vertices.Store2(i*32u+24u,corner.yz)", "Vertices.Store2(i*32u+24u,corner.zy)")
    else:
        mutated = code.hlsl.replace("asuint(p.x)","asuint(p.z)").replace(
            "Position[i*3u+2u]=asuint(p.z)","Position[i*3u+2u]=asuint(p.x)")
    assert mutated != code.hlsl
    with SolidSurfaceReplay(archive=archive,expires=time.monotonic()+120) as tooling:
        tooling._setup()

        def compile_fixture(hlsl, label, generated):
            src_path = tooling.work / (label + ".hlsl")
            dst = tooling.work / (label + ".dxil")
            src_path.write_text(hlsl,encoding="utf-8")
            assert not tooling._run([tooling.dxc,"-T",generated.target,"-E",generated.entry_point,"-HV","2021",
                                     "-O2","-Qstrip_reflect","-Qstrip_debug","-Fo",dst,src_path])
            return dst.read_bytes()

        shader_bytes = {}
        if topology_only:
            # One actual author compilation and one structural filler per stage.
            # The fillers carry no authored shader correctness claim.
            shader_bytes[code.target] = compile_fixture(code.hlsl,"author-mesh",code)
            for row in leaf.shaders:
                generated = row.generated
                if generated.target not in shader_bytes:
                    shader_bytes[generated.target] = compile_fixture(generated.hlsl,"stage-"+generated.target,generated)
        rows = [dict(shader_id=row.shader_id,entry_point=row.generated.entry_point,target=row.generated.target,
                     family=row.generated.family,hlsl_sha256=row.generated.hlsl_sha256,
                     blob=(shader_bytes[row.generated.target] if topology_only else
                           compile_fixture(row.generated.hlsl,"author-"+str(row.shader_id),row.generated)),
                     measured_dxc_version="pinned-linux-fixture-only") for row in leaf.shaders]
        semantic_digest = document.semantic_identity().digest
        model = raster.build_package(document,rows,(96,96),semantic_digest=semantic_digest,allow_test_payloads=True)
        primary, anchor = seal(model,source,slot.shader_id)
        clean, correct = reopen(primary,anchor,slot.shader_id,source)
        donor_blob = compile_fixture(mutated,"donor",code)
        assert correct.blob != donor_blob
        dirty = replace(model,shaders=[replace(row,blob=donor_blob) if row.shader_id==slot.shader_id else row
                                       for row in model.shaders])
        substitute, changed_anchor = seal(dirty,source,slot.shader_id)
        changed, donor = reopen(substitute,changed_anchor,slot.shader_id,source)
        assert anchor["sha256"] != changed_anchor["sha256"]
        assert replace(donor,blob=correct.blob) == correct
        assert replace(changed,shaders=clean.shaders) == clean

        replay = RasterShaderReplay(tooling)
        kwargs = dict(hlsl=code.hlsl,slot=slot.shader_id,entry_point=code.entry_point,target=code.target,
                      thread_group=code.thread_group,family=code.family,
                      stencil_count=None if topology_only else 1026,actual_platform="linux",
                      mesh_shape=((1,1922,2136,11520,1) if topology_zero else (7,1026,1184,6144,0))
                      if topology_only else None)
        match = replay._verify(actual_dxil=correct.blob,**kwargs)
        assert match["actual_dxil_sha256"] == digest(correct.blob) and tooling.compile_count == 1
        if topology_only and not topology_zero:
            from raster_shader_verify import mesh_topology_ir
            ((_, original_ir), _), = replay.compiled.values()
            imprecise = original_ir.replace(b" = fadd float ", b" = fadd fast float ", 1)
            assert imprecise != original_ir
            try:
                mesh_topology_ir(imprecise, kwargs["mesh_shape"])
            except ValueError as exc:
                assert "unexpected fast operations in ordered mesh topology" in str(exc), exc
            else:
                raise AssertionError("mesh topology accepted a fast ordered sum")
        try:
            replay._verify(actual_dxil=donor.blob,**kwargs)
        except ValueError as exc:
            assert "differs from independently compiled program" in str(exc), exc
        else:
            raise AssertionError("warm cache accepted same-metadata replacement with re-sealed custody")
        assert tooling.compile_count == 1 and tooling.checked_slots == 1
        return {"role":("linux-only-zero-normal-topology-proof" if topology_zero else
                        "linux-only-topology-proof" if topology_only else "linux-only-stencil-proof"),
                "tool_archive":ARCHIVE_SHA256,
                "source":digest(source),"primary_archive":anchor,"replacement_archive":changed_anchor,
                "primary_dxil":digest(correct.blob),"replacement_dxil":digest(donor.blob),
                "expected_compiles":tooling.compile_count,"warm_replacement_rejected":True}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("archive",type=Path)
    roles = cli.add_mutually_exclusive_group()
    roles.add_argument("--topology",action="store_true",help="exercise the smooth-normal sealed topology role")
    roles.add_argument("--topology-zero",action="store_true",help="exercise the level-one zero-normal topology role")
    args = cli.parse_args()
    print(json.dumps(run(args.archive,topology_only=args.topology,topology_zero=args.topology_zero),sort_keys=True))
