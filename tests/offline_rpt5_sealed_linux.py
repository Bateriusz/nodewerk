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


def run(archive):
    src = ROOT / "fixtures/nw06/raster-generated/repeated-box.nwgraph"
    source = src.read_bytes()
    document = compiler.load_graph(src)
    leaf = raster.lower_program(document,(96,96))
    slot, = (row for row in leaf.shaders if row.generated.entry_point == wire.STENCIL_ENTRY)
    code = slot.generated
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

        rows = [dict(shader_id=row.shader_id,entry_point=row.generated.entry_point,target=row.generated.target,
                     family=row.generated.family,hlsl_sha256=row.generated.hlsl_sha256,
                     blob=compile_fixture(row.generated.hlsl,"author-"+str(row.shader_id),row.generated),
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
                      thread_group=code.thread_group,family=code.family,stencil_count=1026,actual_platform="linux")
        match = replay._verify(actual_dxil=correct.blob,**kwargs)
        assert match["actual_dxil_sha256"] == digest(correct.blob) and tooling.compile_count == 1
        try:
            replay._verify(actual_dxil=donor.blob,**kwargs)
        except ValueError as exc:
            assert "differs from independently compiled program" in str(exc), exc
        else:
            raise AssertionError("warm cache accepted same-metadata replacement with re-sealed custody")
        assert tooling.compile_count == 1 and tooling.checked_slots == 1
        return {"role":"linux-only-stencil-proof", "tool_archive":ARCHIVE_SHA256,
                "source":digest(source),"primary_archive":anchor,"replacement_archive":changed_anchor,
                "primary_dxil":digest(correct.blob),"replacement_dxil":digest(donor.blob),
                "expected_compiles":tooling.compile_count,"warm_replacement_rejected":True}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("archive",type=Path)
    print(json.dumps(run(cli.parse_args().archive),sort_keys=True))
