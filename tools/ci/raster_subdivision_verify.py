"""Independent receipt for exact sealed RPT5 initialization, never playback."""
from hashlib import sha256
import re
import time
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import nwp_raster_grouped as wire

ROLE = "raster_subdivision_programs_v1"
FORMAT = "nodewerk.raster-subdivision-program-replay"
HEX64 = re.compile(r"[a-f0-9]{64}")


def need(condition, message):
    if not condition:
        raise ValueError("subdivision program replay: " + message)


def digest(data):
    return sha256(data).hexdigest()


def artifact_identity(value):
    need(type(value) is dict and {"id","sha256"} <= value.keys() <= {"id","sha256","size","index_sha256"}
         and type(value["id"]) is str and re.fullmatch(r"[1-9][0-9]{0,19}",value["id"])
         and all(type(value[k]) is str and HEX64.fullmatch(value[k])
                 for k in ("sha256","index_sha256") if k in value)
         and ("size" not in value or type(value["size"]) is int and 0 < value["size"] < 32*1024**2),
         "missing or invalid authenticated archive identity")
    return value


def validate_receipt(proof, *, mode=None, extent=None, binding=None):
    from solid_surface_shader_verify import ARCHIVE_SHA256
    need(type(proof) is dict and set(proof) == {"format", "version", "mode", "extent", "binding",
         "compiler", "verifier_archive", "records", "distinct_compiles", "matched_slots"} and
         proof["format"] == FORMAT and type(proof["version"]) is int and proof["version"] == 1
         and proof["mode"] in ("linked", "standalone") and (mode is None or proof["mode"] == mode)
         and type(proof["extent"]) is list and len(proof["extent"]) == 2
         and all(type(value) is int and value > 0 for value in proof["extent"])
         and proof["compiler"] == "1.8.2407.7" and proof["verifier_archive"] == ARCHIVE_SHA256 and type(proof["binding"]) is dict
         and (extent is None or list(extent) == proof["extent"])
         and (binding is None or all(proof["binding"].get(k) == v for k,v in binding.items())),
         "receipt mode, artifact binding or schema differs")
    rows = proof["records"]
    need(type(rows) is list and rows and type(proof["matched_slots"]) is int and proof["matched_slots"] == len(rows) and
         type(proof["distinct_compiles"]) is int and 0 < proof["distinct_compiles"] <= len(rows),
         "incomplete actual program receipts")
    keys = {"owner", "previous", "position", "root", "shader", "init", "groups", "parameter_sha256", "table_sha256",
            "hlsl_sha256", "windows_dxil_sha256", "linux_dxil_sha256", "canonical_ir_sha256"}
    for row in rows:
        need(type(row) is dict and set(row) == keys and
             all(type(row[k]) is int and row[k] >= (0 if k == "init" else 1) for k in keys if not k.endswith("sha256"))
             and all(type(row[k]) is str and HEX64.fullmatch(row[k]) for k in keys if k.endswith("sha256")),
             "invalid source-selected slot receipt")
    need([row["owner"] for row in rows] == sorted(set(row["owner"] for row in rows))
         and len({row["root"] for row in rows}) == len(rows) and len({row["shader"] for row in rows}) == len(rows),
         "reused stencil owner, root or shader receipt")
    return proof


def verify_programs(model, *, resources, parameters, roots, initialization, shaders, extent,
                    mode, binding, archive=None, expires=None, replay=None, tooling=None):
    """Deduplicate expected compilation, never validation of actual sealed bytes."""
    from raster_shader_verify import RasterShaderReplay
    from solid_surface_shader_verify import ARCHIVE_SHA256, SolidSurfaceReplay

    expected = wire.stencil_fingerprints(parameters, roots, initialization)
    actual = wire.stencil_fingerprints(model.parameters, model.root_signatures, model.initialization)
    expected_ids = {row["shader"] for row in expected}
    need(expected == actual and expected_ids == {sid for sid, code in shaders.items() if code.entry_point == wire.STENCIL_ENTRY}
         and expected_ids == {row.shader_id for row in model.shaders if row.entry_point == wire.STENCIL_ENTRY},
         "stencil root, upload, shader slots or source table bytes differ")
    if not expected:
        return None
    need(mode in ("linked","standalone") and type(binding) is dict and bool(binding)
         and model.capability.toolchain_dxc_version == "1.8.2407.7"
         and model.capability.toolchain_identity == "dxc:1.8.2407.7", "missing sealed Windows DXC or artifact authority")
    sealed = {shader.shader_id: shader for shader in model.shaders}
    resources = {resource.resource_id: resource for resource in resources}
    needs = []
    for row in expected:
        sid = row["shader"]
        code, actual_shader = shaders[sid], sealed[sid]
        required = (wire.STENCIL_ENTRY, "cs_6_0", wire.INIT, (64,1,1))
        actual_shape = (actual_shader.entry_point, actual_shader.target, actual_shader.family,
                        (actual_shader.thread_group_x,actual_shader.thread_group_y,actual_shader.thread_group_z))
        need(actual_shader.root_signature_id == row["root"] and
             (code.entry_point, code.target, code.family, code.thread_group) == required == actual_shape,
             "sealed stencil shader kind, root or group differs")
        needs.append((row,code,actual_shader,resources[row["position"]].size_bytes//12))
    from contextlib import nullcontext
    records = []
    with (nullcontext(tooling) if tooling is not None else SolidSurfaceReplay(archive=archive, expires=expires)) as tools:
        active = RasterShaderReplay(tools) if replay is None else replay
        baseline = (tools.checked_slots, tools.compile_count)
        for row,code,actual_shader,count in needs:
            need(expires is None or time.monotonic() < expires, "verification deadline expired")
            verified = active.verify(hlsl=code.hlsl, slot=row["shader"], actual_dxil=actual_shader.blob,
                                     entry_point=code.entry_point,target=code.target,thread_group=code.thread_group,
                                     family=code.family,stencil_count=count)
            need(verified["windows_dxil_sha256"] == digest(actual_shader.blob), "receipt failed to bind actual closed slot")
            records.append({**row, "hlsl_sha256": code.hlsl_sha256, **verified})
        distinct = len({(code.hlsl_sha256,count) for _,code,_,count in needs})
        if replay is None:
            need(tools.checked_slots - baseline[0] == len(records) and tools.compile_count - baseline[1] == distinct,
                 "unobserved actual slot or stale compiler cache")
    return validate_receipt({"format": FORMAT, "version": 1, "mode": mode, "extent": list(extent),
        "binding": binding, "compiler": "1.8.2407.7", "verifier_archive": ARCHIVE_SHA256,
        "records": records, "matched_slots": len(records), "distinct_compiles": distinct}, extent=extent, binding=binding)


def _pe_loader_contract(image, options, directories, topology):
    """Check stock AMD64 image mapping and bounded import ranges statically."""
    import struct
    section_alignment, file_alignment = struct.unpack_from("<II",image,options+32)
    image_size, header_size = struct.unpack_from("<II",image,options+56)
    power_of_two = lambda x: x > 0 and not x & (x-1)
    need(power_of_two(file_alignment) and 512 <= file_alignment <= 65536
         and power_of_two(section_alignment) and section_alignment >= max(4096,file_alignment)
         and image_size > 0 and image_size % section_alignment == 0
         and header_size > 0 and header_size % file_alignment == 0,
         "invalid PE image or section alignment")
    sections = topology["sections"]
    spans = sorted((sec["virtual_address"],sec["virtual_address"]+
                    max(sec["virtual_size_bytes"],sec["raw_size_bytes"])) for sec in sections)
    need(sections and all(header_size <= start < end <= image_size and start % section_alignment == 0
                          for start,end in spans)
         and all(left[1] <= right[0] for left,right in zip(spans,spans[1:]))
         and all(not sec["raw_size_bytes"] or
                 sec["raw_ptr"] % file_alignment == sec["raw_size_bytes"] % file_alignment == 0 for sec in sections),
         "invalid PE virtual image mapping")

    def mapping(rva, size):
        for sec in sections:
            offset = rva-sec["virtual_address"]
            length = min(sec["virtual_size_bytes"],sec["raw_size_bytes"])
            if 0 <= offset < length and size <= length-offset:
                start = sec["raw_ptr"]+offset
                return start,length-offset
        raise ValueError("PE import points outside the mapped image")

    need(directories > 12, "missing PE import or address-table directory")
    table_rva, table_size = struct.unpack_from("<II",image,options+112+8)
    iat_rva, iat_size = struct.unpack_from("<II",image,options+112+12*8)
    need(table_rva and table_size >= 40 and iat_rva and iat_rva % 8 == 0 and iat_size >= 16 and iat_size % 8 == 0,
         "missing required import descriptor or address table")
    table, _ = mapping(table_rva,table_size)
    mapping(iat_rva,iat_size)
    dlls = []
    for offset in range(table,table+table_size-19,20):
        original,timestamp,forward,name,first_thunk = struct.unpack_from("<IIIII",image,offset)
        if not (original or timestamp or forward or name or first_thunk):
            need(dlls == topology["imports"], "PE imports do not match mapped descriptors")
            return
        need(name and first_thunk and first_thunk % 8 == 0 and
             iat_rva <= first_thunk <= iat_rva+iat_size-16, "invalid PE import FirstThunk/IAT")
        name_offset,name_len = mapping(name,1)
        end = image.find(b"\0",name_offset,name_offset+min(name_len,256))
        need(end > name_offset, "unterminated PE DLL name")
        dlls.append(image[name_offset:end].decode("ascii"))
        lookup = original or first_thunk
        need(lookup % 8 == 0, "unaligned PE import lookup table")
        start, length = mapping(lookup,16)
        available = min(length//8,(iat_rva+iat_size-first_thunk)//8,65536)
        for index in range(available):
            value, = struct.unpack_from("<Q",image,start+8*index)
            if value == 0:
                need(index > 0, "empty PE import thunk")
                break
            if value & (1 << 63):
                need(value & 0x7fffffffffff0000 == 0, "invalid PE ordinal thunk")
            else:
                hint, room = mapping(value,4)
                end = image.find(b"\0",hint+2,hint+min(room,4096))
                need(end > hint+2, "unterminated PE import symbol")
        else:
            raise ValueError("missing bounded PE thunk terminator")
    raise ValueError("missing PE import descriptor terminator")


def _verify_standalone_pe(image, embedded_manifest, facts):
    import struct
    import dependency_check
    import nw05_export as exporter
    import nw11_pe_dependencies

    try:
        pe_offset, = struct.unpack_from("<I",image,0x3c)
        opt_size, = struct.unpack_from("<H",image,pe_offset+20)
        options = pe_offset + 24
        need(pe_offset >= 64 and opt_size >= 112 and options+opt_size <= len(image),
             "invalid PE optional-header bounds")
        directories, = struct.unpack_from("<I",image,options+108)
        need(directories <= 16 and 112+directories*8 <= opt_size, "invalid PE directory bounds")
        topology = dependency_check.parse_pe64_sections_and_imports(image)
        entry, = struct.unpack_from("<I",image,options+16)
        headers, = struct.unpack_from("<I",image,options+60)
        sects = topology["sections"]
        ranges = sorted((sec["raw_ptr"], sec["raw_ptr"] + sec["raw_size_bytes"])
                        for sec in sects if sec["raw_size_bytes"])
        need(topology["machine"] == 0x8664 and topology["characteristics"] & 2
             and not topology["characteristics"] & 0x2000 and opt_size >= 112
             and pe_offset+24+opt_size+40*len(sects) <= headers <= len(image)
             and all(headers <= start < end <= len(image) for start,end in ranges)
             and all(left[1] <= right[0] for left,right in zip(ranges,ranges[1:]))
             and all(not sec["characteristics_flags"] & 0x80000000
                     for sec in sects if sec["characteristics_flags"] & 0x20000000)
             and any(sec["name"] == ".text" and sec["characteristics_flags"] & 0x20000000
                     and 0 <= entry-sec["virtual_address"] < min(sec["virtual_size_bytes"],sec["raw_size_bytes"])
                     for sec in sects), "standalone AMD64 executable section or entry differs")
        _pe_loader_contract(image,options,directories,topology)
        imports = exporter._pe_runtime_dependencies(image)
        need(bool(imports) and not topology["delay_imports"]
             and not nw11_pe_dependencies.forbidden(topology["imports"])
             and facts["retained"]["dependencies"] == imports
             and facts["dependencies_source"] == "specialized-pe-imports",
             "standalone PE import closure differs")
        candidates = [sec for sec in sects if sec["name"] == ".rdata"]
        need(len(candidates) == 1, "standalone PE lacks unique manifest section")
        section = candidates[0]
        flags = section["characteristics_flags"]
        need(flags & 0x40000000 and flags & 0x40 and not flags & 0xA0000000,
             "manifest section is not initialized read-only data")
        start = section["raw_ptr"]
        end = start + min(section["raw_size_bytes"],section["virtual_size_bytes"])
        head = struct.pack("<Q",exporter.MANIFEST_BINDING_HEAD)
        tail = struct.pack("<Q",exporter.MANIFEST_BINDING_TAIL)
        offsets = [i for i in range((start+7)//8*8,end-23,8) if image[i:i+8] == head and image[i+16:i+24] == tail]
        need(len(offsets) == 1 and image[offsets[0]+8:offsets[0]+16] ==
             struct.pack("<Q",exporter._manifest_fnv64(embedded_manifest)),
             "standalone executable manifest binding differs")
        seal = offsets[0]+8
        return digest(image[:seal] + bytes(8) + image[seal+8:])
    except (ValueError, KeyError, TypeError, struct.error, exporter.ExportError) as error:
        raise ValueError(f"standalone sealed PE closure rejected: {error}") from error


def verify_standalone(source_path, package_raw, executable, manifest, *, binding, archive=None,
                      expires=None, frozen_evidence=None):
    """Re-open the ordinary sealed NW-06 Common export from authenticated source."""
    import nw03_compiler as compiler
    import nw05_export as exporter
    import nw05_optimizer as optimizer
    import nw06_raster as raster
    import nwp_package as nwp

    document = compiler.load_graph(source_path)
    settings = exporter.ExportSettings()
    optimized = optimizer.optimize_graph(document, quantization_tolerance=settings.quantization_tolerance,
        fusion_enabled=settings.fusion_enabled, fusion_max_nodes=settings.fusion_max_nodes,
        fusion_max_expression_bytes=settings.fusion_max_expression_bytes)
    extent = exporter._graph_render_dimensions(document, optimized)
    document = optimized.materialize_document(generation_modes=exporter._generation_mode_map(optimized, settings),
                                               apply_accepted_fusions=False)
    from dataclasses import replace
    optimized = replace(optimized, settings=compiler.normalise_nw06_settings(optimized.settings))
    leaf = raster.lower_program(document, extent)
    model = nwp.decode_package(package_raw, allow_dev=False)
    frame = (*leaf.frame_body, nwp.Instruction("frame.present", (nwp.InstructionOperand("resource_ref",leaf.output_id),)))
    need((tuple(model.resources),tuple(model.parameters),tuple(model.root_signatures),
          tuple(model.initialization),tuple(model.frame)) ==
         (leaf.resources,leaf.parameters,leaf.roots,leaf.initialization,frame),
         "standalone sealed source and package program differ")
    roles = {row.shader_id:row.generated for row in leaf.shaders}
    import nwp_raster_mesh_topology as topology_wire
    from raster_mesh_topology_verify import ROLE as TOPOLOGY, verify_programs as verify_topology
    rows = wire.stencil_fingerprints(leaf.parameters, leaf.roots, leaf.initialization)
    topology = topology_wire.fingerprints(leaf.parameters, leaf.roots, leaf.initialization)
    fingerprint = {"graph": optimized.ir_sha256(), "roles": [
        {"id": row.shader_id,"root":row.root_signature_id,"target":row.generated.target,
         "family":row.generated.family,"hlsl":row.generated.hlsl_sha256} for row in leaf.shaders]}
    if rows:
        fingerprint[wire.STENCIL_FINGERPRINT] = rows
    if topology:
        fingerprint[topology_wire.FINGERPRINT] = topology
    need(model.capability.compiler_fingerprint == "sha256:v1:" + digest(nwp.canonical_json_bytes(fingerprint)),
         "standalone independently lowered compiler fingerprint differs")
    need(len(model.shaders) == len(leaf.shaders) and all(
        (actual.shader_id,actual.root_signature_id,actual.entry_point,actual.target,actual.family,
         (actual.thread_group_x,actual.thread_group_y,actual.thread_group_z),actual.flags) ==
        (row.shader_id,row.root_signature_id,row.generated.entry_point,row.generated.target,row.generated.family,
         row.generated.thread_group,0) for actual,row in zip(model.shaders, leaf.shaders, strict=True)),
         "standalone shader descriptor roster differs")
    embedded_nwp, embedded_manifest = exporter.extract_embedded_package(executable)
    need(package_raw == embedded_nwp and (manifest == embedded_manifest or
         len(embedded_manifest) == 32 and bytes.fromhex(digest(manifest)) == embedded_manifest),
         "standalone companion does not bind package and manifest bytes")
    from production_distribution import object_json
    facts = object_json(manifest)
    unsigned = {key:value for key,value in facts.items() if key != "manifest_sha256"}
    need(facts["manifest_sha256"] == "sha256:v1:" + digest(nwp.canonical_json_bytes(unsigned))
         and facts["artifact_profile_id"] == nwp.COMMON_PROFILE_ID
         and facts["artifact_requirements_digest"] == model.capability.requirements_digest
         and facts["optional_artifact"] is False
         and facts.get("package_sha256",digest(package_raw)) == digest(package_raw),
         "standalone companion manifest digest or profile differs")
    image_end = len(executable)-len(package_raw)-len(embedded_manifest)-exporter.EMBED_FOOTER_SIZE
    if frozen_evidence is not None:
        receipt,context,checker,checker_log = frozen_evidence
        _check_frozen_static(receipt,context,package_raw,executable,manifest,checker,checker_log,extent=extent)
    else:
        _verify_standalone_pe(executable[:image_end], embedded_manifest, facts)
    for row in (*rows,*topology):
        code = roles[row["shader"]]
        actual_shader = next(record for record in model.shaders if record.shader_id == row["shader"])
        manifest_rows = [entry for entry in facts["shaders"] if entry["specialization_id"] == code.specialization_id]
        need(len(manifest_rows) == 1 and
             (manifest_rows[0]["target"],manifest_rows[0]["hlsl_sha256"],manifest_rows[0]["blob_sha256"],
              manifest_rows[0]["blob_bytes"]) ==
             (code.target,code.hlsl_sha256,digest(actual_shader.blob),len(actual_shader.blob)),
             "standalone manifest raster shader binding differs")
    from solid_surface_shader_verify import SolidSurfaceReplay
    typed_inputs = dict(resources=leaf.resources, parameters=leaf.parameters, roots=leaf.roots,
        initialization=leaf.initialization, shaders=roles, extent=extent, mode="standalone",
        binding={**binding, "package_sha256": digest(package_raw), "pe_sha256": digest(executable),
                 "manifest_sha256": digest(manifest), "source_sha256": digest(source_path.read_bytes())},
        expires=expires)
    with SolidSurfaceReplay(archive=archive, expires=expires) as tools:
        stencil_proof = verify_programs(model, tooling=tools, **typed_inputs)
        topology_proof = verify_topology(model, tooling=tools, **typed_inputs)
    if topology_proof is not None:
        return {"format":"nodewerk.standalone-raster-replays","version":1,"roles": {
            role:proof for role,proof in ((ROLE,stencil_proof),(TOPOLOGY,topology_proof)) if proof is not None}}
    return stencil_proof if stencil_proof is not None else topology_proof

FOCUSED_ROLE = "rpt5-standalone-stencils.v1"
SELECTOR = "tests/test_ci_production_distribution.py::test_real_windows_rpt5_standalone_subdivision_transport"
SOURCE = "fixtures/nw06/raster-generated/repeated-box.nwgraph"


FROZEN_BUILD = "frozen-build.json"
FROZEN_LOADER = "frozen-loader.json"
ASSET_FLAG = "--verify-assets"
FROZEN_CONFIGURATION = {
    "NW05_FROZEN_EMBEDDED_SPECIALIZATION":"ON",
    "NW_BUILD_PROFILE":"release",
    "NW_ACTIVE_TOOLCHAIN_ID":"msvc-ltcg",
    "NW_ENFORCE_PINNED_TOOLCHAIN":"ON",
    "NW10_COMPACT_PACKAGE":"OFF",
    "NW_CI_FAST_BUILD":"OFF",
    "NW_GENERATED_PLAYER_AUDIO":"OFF",
}


def _frozen_static_identity(context, configuration, source_sha, unsealed_pe_sha,
                            package, executable, companion, checker, checker_log):
    return {"role":"rpt5-frozen-linked-static.v1","identity":context,"configuration":configuration,
            "generated_cpp_sha256":source_sha,"unsealed_pe_sha256":unsealed_pe_sha,
            "package_sha256":digest(package),"pe_sha256":digest(executable),"manifest_sha256":digest(companion),
            "checker_sha256":checker["sha256"],"checker_log_sha256":digest(checker_log),
            "native_exe_loader":"not-run","physical_gpu":"not-run"}


def _check_frozen_static(receipt, context, package, executable, manifest, checker, checker_log, *, extent):
    """Authenticate one actual frozen PE build; do not claim its launcher ran."""
    import json
    from pathlib import PureWindowsPath
    import nw05_export as exporter
    import nwp_package as nwp
    from production_distribution import object_json

    embedded, companion = exporter.extract_embedded_package(executable)
    need(package == embedded and companion == bytes.fromhex(digest(manifest)),
         "frozen singleton requires a digest-bound companion and exact embedded package")
    model = nwp.decode_package(package,allow_dev=False)
    facts = object_json(manifest)
    need(facts["link_metadata"]["memory_budget_bytes"] == exporter.DEFAULT_MEMORY_BUDGET,
         "frozen singleton release memory budget differs")
    # Ordinary direct raster exports need not emit a present_geometry map; use independently lowered source extent.
    emitted = exporter.generate_player_source(package_sha256=digest(package), manifest_sha256=facts["manifest_sha256"],
        manifest=facts, memory_budget_bytes=exporter.DEFAULT_MEMORY_BUDGET,
        width=extent[0],height=extent[1],deferred_manifest_binding=True)
    image = executable[:len(executable)-len(package)-len(companion)-exporter.EMBED_FOOTER_SIZE]
    unsealed_pe_sha = _verify_standalone_pe(image,companion,facts)
    expected = _frozen_static_identity(context,FROZEN_CONFIGURATION,digest(emitted.encode("utf-8")),unsealed_pe_sha,
                                       package,executable,manifest,checker,checker_log)
    need(receipt == expected,"frozen singleton build configuration, compiled source or original linker image differs")
    lines = checker_log.decode("utf-8").splitlines()
    need(len(lines) == 2, "wrong frozen singleton package-checker output")
    argv = json.loads(lines[0])
    need(type(argv) is list and len(argv) == 2 and argv[0] == checker["path"] and
         PureWindowsPath(argv[1]).parts[-2:] == ("artifact","standalone.nwp")
         and lines[1] == f"NW06_NATIVE_CAPABILITY_OK descriptors={model.capability.max_cbv_srv_uav_descriptors_per_frame} "
                         f"root_dwords={model.capability.max_root_signature_dword_cost}",
         "frozen singleton external package checker receipt differs")
    return expected


FROZEN_STREAM_CAP = 4096


def _frozen_loader_contract(context, package, executable, manifest, *, argv0_sha256):
    import nw05_export as exporter
    from production_distribution import object_json

    facts = object_json(manifest)
    need(facts.get("rpt5_frozen_asset_verification") == exporter.FROZEN_RPT5_ASSET_VERIFICATION,
         "finished PE did not opt into the typed frozen CPU-only mode")
    raw,companion = exporter.extract_embedded_package(executable)
    need(raw == package and companion == bytes.fromhex(digest(manifest)),
         "frozen loader artifact does not bind package and companion")
    image = executable[:len(executable)-len(package)-len(companion)-exporter.EMBED_FOOTER_SIZE]
    magic, failure, success = exporter.frozen_rpt5_asset_record(digest(package))
    parts = tuple(text.encode("ascii")+bytes(1) for text in (magic,failure,success))
    need(image.count(b"".join(parts)) == 1 and all(image.count(part) == 1 for part in parts),
         "finished linked image lacks the unique exact typed frozen CPU record")
    need(type(argv0_sha256) is str and HEX64.fullmatch(argv0_sha256), "invalid observed frozen launcher argv0")
    argv0_line = "NW05_FROZEN_ASSETS_ARGV0_SHA256=" + argv0_sha256
    mask = exporter._specialized_implementation_mask(facts)
    return {"role":"rpt5-frozen-linked-cpu-assets.v2","identity":context,"pe_sha256":digest(executable),
        "package_sha256":digest(package),"manifest_sha256":digest(manifest),"hardware":"not-run",
        "argv0":{"role":"owned-frozen-standalone","canonical_path_sha256":argv0_sha256},"observations":[
            {"args":[ASSET_FLAG],"exit":0,
             "stdout":["NW05_LINK_MANIFEST_VERIFIED=1",f"NW05_RUNTIME_IMPLEMENTATION_MASK={mask}",argv0_line,success],"stderr":[]},
            {"args":[ASSET_FLAG,ASSET_FLAG],"exit":10,"stdout":[],"stderr":[argv0_line,failure]}]}


def _frozen_stream(raw):
    from base64 import b64encode
    need(len(raw) <= FROZEN_STREAM_CAP,"oversize frozen launcher stream")
    return {"base64":b64encode(raw).decode("ascii"),"sha256":digest(raw),"length":len(raw)}


def _frozen_stream_lines(record):
    from base64 import b64decode
    need(type(record) is dict and set(record) == {"base64","sha256","length"}
         and type(record["length"]) is int and 0 <= record["length"] <= FROZEN_STREAM_CAP
         and type(record["base64"]) is str and len(record["base64"]) <= 4*((FROZEN_STREAM_CAP+2)//3),
         "invalid frozen launcher stream envelope")
    try:
        raw = b64decode(record["base64"],validate=True)
    except ValueError as exc:
        raise ValueError("invalid frozen launcher stream encoding") from exc
    need(_frozen_stream(raw) == record,"frozen launcher original stream bytes differ from receipt")
    if not raw:
        return []
    normalized = raw.replace(b"\r\n",b"\n")
    need(b"\r" not in normalized and (raw == normalized or raw == normalized.replace(b"\n",b"\r\n"))
         and normalized.endswith(b"\n"),"noncanonical frozen launcher stream line endings")
    lines = normalized[:-1].split(b"\n")
    need(all(line and all(32 <= byte < 127 for byte in line) for line in lines),
         "invalid original frozen launcher stream characters")
    return [line.decode("ascii") for line in lines]


def _verify_frozen_loader(receipt, context, package, executable, manifest):
    from production_distribution import same
    need(type(receipt) is dict and type(receipt.get("argv0")) is dict
         and type(receipt.get("observations")) is list, "invalid frozen launcher original stream receipt")
    expected = _frozen_loader_contract(context,package,executable,manifest,
                                      argv0_sha256=receipt["argv0"].get("canonical_path_sha256"))
    projected = dict(receipt,observations=[])
    for row in receipt["observations"]:
        need(type(row) is dict and set(row) == {"args","exit","stdout","stderr"},
             "invalid frozen launcher original observation")
        projected["observations"].append({**row,"stdout":_frozen_stream_lines(row["stdout"]),
                                          "stderr":_frozen_stream_lines(row["stderr"])})
    need(same(projected,expected),"foreign, omitted or non-CPU frozen launcher result")


def _run_frozen_loader(path, context, package, executable, manifest, build_receipt, cutoff):
    """Two owned Windows commands at most; neither authorizes renderer/device use."""
    import os
    import subprocess
    import nw05_export as exporter
    from production_distribution import object_json
    from tempfile import TemporaryFile
    need(os.name == "nt" and path.name == "standalone.exe" and not path.is_symlink()
         and path.read_bytes() == executable, "foreign or unavailable frozen launcher")
    canonical_path = str(path.resolve(strict=True))
    try:
        argv0_sha256 = digest(canonical_path.encode("ascii"))
    except UnicodeEncodeError as exc:
        raise ValueError("frozen launcher requires an ASCII owned execution path") from exc
    expected = _frozen_loader_contract(context,package,executable,manifest,argv0_sha256=argv0_sha256)
    _,companion = exporter.extract_embedded_package(executable)
    image = executable[:len(executable)-len(package)-len(companion)-exporter.EMBED_FOOTER_SIZE]
    need(build_receipt["configuration"] == FROZEN_CONFIGURATION
         and _verify_standalone_pe(image,companion,object_json(manifest)) == build_receipt["unsealed_pe_sha256"],
         "refusing to run a launcher other than the exact original frozen linked build")
    observed = dict(expected,observations=[])
    for request in expected["observations"]:
        argv = [canonical_path,*request["args"]]
        with TemporaryFile() as stdout, TemporaryFile() as stderr:
            action = "run exact frozen CPU-only asset check"
            result = subprocess.run(argv,cwd=path.parent,stdin=subprocess.DEVNULL,
                stdout=stdout,stderr=stderr,check=False,timeout=cutoff.remaining(action))
            need(result.args == argv,"frozen launcher arguments changed before execution")
            def capture(stream):
                stream.seek(0)
                return _frozen_stream(stream.read(FROZEN_STREAM_CAP+1))
            observation = dict(args=result.args[1:],exit=result.returncode,stdout=capture(stdout),stderr=capture(stderr))
        need({**observation,"stdout":_frozen_stream_lines(observation["stdout"]),
              "stderr":_frozen_stream_lines(observation["stderr"])} == request and path.read_bytes() == executable,
             "native frozen launcher argv0, result or original executable differs")
        cutoff.remaining("seal frozen CPU-only launcher observation")
        observed["observations"].append(observation)
    _verify_frozen_loader(observed,context,package,executable,manifest)
    return observed


def _export_focused(out, private, tool_receipt, end):
    """Owned Windows child; build and load the package in the CPU checker only."""
    from dataclasses import replace
    import os
    import nw05_export as exporter
    import focused_native_setup as setup
    import nwp_package as nwp
    from nw05_optimizer import manifest_bytes
    from ci import release_inputs

    context = setup.focused_context(SELECTOR)
    facts = setup.read(tool_receipt)
    need(facts["identity"] == context, "foreign private Windows build inputs")
    tools = facts["tools"]
    cutoff = setup.guard.Deadline(end, "RPT5 ordinary standalone CPU build")
    setup.guard.verify_tools(tools, cutoff)
    os.environ.update(NW_CI_SHARED_DIGEST_HELPER=tools["nw02"]["path"],
                      NW_CI_SHARED_DIGEST_SHA256=tools["nw02"]["sha256"],
                      NW_CI_SHARED_DIGEST_SOURCE=context["source_sha"])
    frozen = private / "frozen-link"
    exported = exporter.export_graph(ROOT / SOURCE, private / "ordinary", dxc_executable=tools["dxc.exe"]["path"],
        settings=replace(exporter.ExportSettings(), player_template=tools["template"]["path"],
                         specialized_build_root=str(frozen), frozen_embedded_specialization=True))
    artifact = exported.artifacts[nwp.COMMON_PROFILE_ID]
    need(artifact.executable_bytes is not None, "ordinary standalone link was not produced")
    out.mkdir()
    from production_distribution import git
    raw = git(ROOT, "show", context["source_sha"] + ":" + SOURCE)
    (out / "source.nwgraph").write_bytes(raw)
    (out / "standalone.nwp").write_bytes(artifact.package_bytes)
    (out / "standalone.exe").write_bytes(artifact.executable_bytes)
    manifest = manifest_bytes(artifact.manifest)
    (out / "link-manifest.json").write_bytes(manifest)
    setup.setup_command(cutoff, cutoff, [tools["checker"]["path"], out / "standalone.nwp"],
                        cwd=private, log=out / "checker.log", timeout=cutoff.remaining("read standalone NWP"))
    cache = release_inputs.cache_entries(frozen)
    configuration = {key:cache[key][1] for key in FROZEN_CONFIGURATION}
    need(configuration == FROZEN_CONFIGURATION,"specialized build did not use the exact frozen configuration")
    source = Path(cache["NW05_GENERATED_PLAYER_SOURCE"][1]).resolve(strict=True)
    need(source.parent == frozen.resolve(strict=True) / "nw05-generated-src",
         "generated source is outside the frozen build")
    raw_image = (frozen / "nw05-generated/nw05_generated_player.exe").read_bytes()
    receipt = _frozen_static_identity(context,configuration,digest(source.read_bytes()),digest(raw_image),
        artifact.package_bytes,artifact.executable_bytes,manifest,tools["checker"],(out/"checker.log").read_bytes())
    # Separate static linkage/external package checking from the linked EXE’s CPU-only observation.
    setup.guard.seal(out/FROZEN_BUILD,receipt,cutoff)
    loader = _run_frozen_loader(out/"standalone.exe",context,artifact.package_bytes,artifact.executable_bytes,manifest,receipt,cutoff)
    setup.guard.seal(out/FROZEN_LOADER,loader,cutoff)
    setup.guard.verify_tools(tools, cutoff)


def run_focused():
    import os
    import shutil
    import sys
    from pathlib import Path
    from tempfile import mkdtemp
    import focused_native_setup as setup
    from start004_focused import RELEASE_SETUP_SECONDS, evidence_root, release_setup, selected_context

    context = selected_context(SELECTOR)
    out = evidence_root("rpt5-standalone-stencils")
    started = time.monotonic()
    work = setup.guard.Deadline(started + 650, "focused RPT5 build and retention")
    cleanup = setup.guard.Deadline(work.expires + 20, "focused RPT5 retirement and seal")
    scratch = Path(mkdtemp(prefix="rpt5-stencils-", dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT), "standalone scratch is in checkout")
    try:
        private = scratch / "work"
        private.mkdir()
        release_setup(out, scratch, context, min(work.expires, started + RELEASE_SETUP_SECONDS - 20))
        setup.setup_command(work, cleanup, [sys.executable, "-B", __file__, "build", out / "artifact", private,
                            out / "release-setup.json", str(work.expires)], cwd=private, log=out / "export.log",
                            timeout=work.remaining("ordinary export"))
        # The authenticated Windows channel retains one compact evidence packet.
        need(sum(path.stat().st_size for path in out.rglob("*") if path.is_file()) < 32*1024**2,
             "standalone evidence exceeds the focused custody bound")
        cleanup.call("retire private Windows work", shutil.rmtree, scratch)
        setup.seal(out, FOCUSED_ROLE, context, cleanup)
    except BaseException as exc:
        setup.guard.save_failure(out / "receipt.json", {"identity":context,"status":"stopped","reason":str(exc)})
        raise


def receive_standalone(out, focused_receipt, expected, artifact, *, archive=None, expires=None):
    """Independent Linux receiver for the existing verified Focused ZIP."""
    import focused_native_setup as setup
    import production_distribution as shipping

    artifact_identity(artifact)
    need(set(artifact) == {"id","sha256","size"}, "missing authenticated Focused archive size")
    need(set(expected) >= {"repository","source_sha","head_sha","tree","run_id","run_attempt","base_sha",
                           "pr_number","source_ref"}, "missing focused run authority")
    receipt = setup.read(focused_receipt)
    need(receipt["requested"] == receipt["collected"] == [SELECTOR]
         and set(receipt["results"]) == {SELECTOR}, "standalone Focused proof must be an exact singleton")
    out = shipping.ordinary_root(out)
    context = setup.receive(out, focused_receipt, FOCUSED_ROLE, SELECTOR, expected)
    files = {"source.nwgraph","standalone.nwp","standalone.exe","link-manifest.json","checker.log",FROZEN_BUILD,FROZEN_LOADER}
    folder = out / "artifact"
    need(set(shipping.inventory(folder)) == files, "unexpected standalone package companions")
    receipt = setup.read(out / "release-setup.json")
    need(receipt["identity"] == context, "standalone receipt is from another attempt")
    shipping.verify_build_facts(receipt["build"], {"source":context["source_sha"]}, ROOT, native=True)
    src = shipping.members.member(folder,"source.nwgraph")
    need(src.read_bytes() == shipping.git(ROOT,"show",context["source_sha"]+":"+SOURCE),
         "standalone editable source differs from authenticated Git")
    binding = {"repository":context["repository"],"source":context["source_sha"],"tree":context["tree"],
               "run":context["run_id"],"attempt":context["run_attempt"],"pr":context["pr_number"],
               "selector":SELECTOR,"artifact":artifact,"receipt_sha256":digest(focused_receipt.read_bytes())}
    package,executable,manifest = (shipping.members.member(folder,name).read_bytes() for name in
        ("standalone.nwp","standalone.exe","link-manifest.json"))
    frozen_record = shipping.members.member(folder,FROZEN_BUILD)
    frozen_evidence = (setup.read(frozen_record),context,receipt["tools"]["checker"],
                       shipping.members.member(folder,"checker.log").read_bytes())
    loader = shipping.members.member(folder,FROZEN_LOADER)
    _verify_frozen_loader(setup.read(loader),context,package,executable,manifest)
    binding.update(frozen_static_receipt_sha256=digest(frozen_record.read_bytes()),
                   frozen_loader_receipt_sha256=digest(loader.read_bytes()),native_exe_loader="verified-cpu-only")
    proof = verify_standalone(src,package,executable,manifest,binding=binding,archive=archive,
                              expires=expires,frozen_evidence=frozen_evidence)
    # This one named Focused selector still claims L3 stencil evidence. A
    # topology-only ordinary export belongs to the separate ordinary receiver.
    need(proof is not None and (proof.get("format") != "nodewerk.standalone-raster-replays"
         or ROLE in proof["roles"]), "required standalone L3 role was not actually verified")
    return proof


ORDINARY_CAP = 32 * 1024**2


def stage_ordinary_zip(source, exported, ordinary_zip, *, source_sha256, expires):
    """Seal a completed NW-05 Common export before upload, under its owner's deadline.

    The source digest comes from Git. The receiver separately requires the
    provider's identity for the original ZIP and re-lowers the enclosed source.
    """
    from math import isfinite
    from zipfile import ZipFile, ZipInfo
    import nw05_export as exporter
    import nwp_package as nwp
    from production_distribution import object_json

    def before_expiry():
        need(isfinite(expires) and time.monotonic() < expires, "ordinary standalone staging deadline expired")

    before_expiry()
    need(exported.is_dir() and not exported.is_symlink(), "invalid ordinary Common export directory")
    stem = exporter._profile_file_stem(nwp.COMMON_PROFILE_ID)
    remaining = ORDINARY_CAP
    members = {}
    for name, path in (("source.nwgraph", source), ("standalone.nwp", exported / (stem + ".nwp")),
                       ("standalone.exe", exported / (stem + ".exe")),
                       ("link-manifest.json", exported / "link-manifest.json")):
        before_expiry()
        need(path.is_file() and not path.is_symlink(), "missing or linked ordinary export member " + name)
        size = path.stat().st_size
        need(0 < size < remaining, "empty or oversized ordinary export member " + name)
        with path.open("rb") as stream:
            data = stream.read(size + 1)
        need(len(data) == size, "ordinary export member extent changed")
        members[name] = data
        remaining -= size
    need(digest(members["source.nwgraph"]) == source_sha256, "ordinary export source differs from authenticated Git")
    manifest = members["link-manifest.json"]
    facts = object_json(manifest)
    need(facts.get("artifact_profile_id") == nwp.COMMON_PROFILE_ID and facts.get("optional_artifact") is False
         and facts.get("dependencies_source") == "specialized-pe-imports", "expected a linked Common export")
    need(exporter.extract_embedded_package(members["standalone.exe"]) == (members["standalone.nwp"], manifest),
         "ordinary export executable does not bind package and manifest bytes")
    before_expiry()
    stream = ordinary_zip.open("xb")
    try:
        with stream:
            with ZipFile(stream, "w") as archive:
                for name, data in members.items():
                    before_expiry()
                    archive.writestr(ZipInfo(name), data)
            need(stream.tell() < ORDINARY_CAP, "oversized ordinary standalone archive")
        before_expiry()
    except BaseException:
        ordinary_zip.unlink(missing_ok=True)
        raise


def receive_ordinary_zip(ordinary_zip, identity, *, archive=None, expires=None):
    """Verify an ordinary standalone exporter archive, not a Focused receipt.

    The caller authenticates the Git source hash and original provider archive
    outside this command. This reader reopens the exact archive, source, PE
    and package; authored source alone demands the applicable raster roles.
    """
    from io import BytesIO
    from pathlib import Path
    from stat import S_IFMT, S_IFREG
    from tempfile import TemporaryDirectory
    from zipfile import ZipFile

    cap = ORDINARY_CAP
    def before_expiry():
        need(expires is None or time.monotonic() < expires,"ordinary standalone custody deadline expired")
    before_expiry()
    need(type(identity) is dict and set(identity) ==
         {"repository","source","tree","run","attempt","source_sha256","artifact"},
         "wrong ordinary standalone source and archive authority")
    artifact = artifact_identity(identity["artifact"])
    need(set(artifact) == {"id","sha256","size"} and
         type(identity["repository"]) is str and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",identity["repository"])
         and all(type(identity[k]) is str and re.fullmatch(r"[a-f0-9]{40}",identity[k]) for k in ("source","tree"))
         and all(type(identity[k]) is str and re.fullmatch(r"[1-9][0-9]{0,19}",identity[k]) for k in ("run","attempt"))
         and type(identity["source_sha256"]) is str and HEX64.fullmatch(identity["source_sha256"]),
         "wrong ordinary standalone source, run or attempt")
    need(ordinary_zip.is_file() and not ordinary_zip.is_symlink() and
         ordinary_zip.stat().st_size == artifact["size"], "ordinary standalone archive size or path differs")
    with ordinary_zip.open("rb") as stream:
        raw = stream.read(cap)
    need(len(raw) == artifact["size"] and digest(raw) == artifact["sha256"],
         "ordinary standalone archive differs from authenticated original")
    members = {"source.nwgraph","standalone.nwp","standalone.exe","link-manifest.json"}
    with ZipFile(BytesIO(raw)) as zipped:
        info = zipped.infolist()
        need(len(info) == len(members) and {row.filename for row in info} == members and
             0 < sum(row.file_size for row in info) < cap, "wrong or oversized ordinary standalone member roster")
        output = {}
        for row in info:
            before_expiry()
            need(row.filename == row.orig_filename and not row.is_dir() and not (row.flag_bits & 1)
                 and S_IFMT(row.external_attr >> 16) in (0,S_IFREG) and row.file_size > 0,
                 "unsafe ordinary standalone archive member")
            with zipped.open(row) as stream:
                data = stream.read(row.file_size+1)
            need(len(data) == row.file_size, "ordinary standalone archive member extent differs")
            output[row.filename] = data
    before_expiry()
    source = output["source.nwgraph"]
    need(digest(source) == identity["source_sha256"], "ordinary standalone editable source differs from authenticated Git")
    with TemporaryDirectory(prefix="rpt5-ordinary-receive-") as private:
        source_path = Path(private) / "source.nwgraph"
        source_path.write_bytes(source)
        proof = verify_standalone(source_path, output["standalone.nwp"], output["standalone.exe"],
                                  output["link-manifest.json"], binding=identity, archive=archive, expires=expires)
    need(proof is not None, "ordinary standalone source demanded no verified typed raster role")
    return proof


def receive_zip(focused_zip, expected, artifact, *, archive=None, expires=None):
    """Check the authenticated Actions ZIP bytes before exposing any member."""
    from hashlib import file_digest
    from tempfile import TemporaryDirectory
    from zipfile import ZipFile
    from stat import S_IFMT, S_IFREG, S_IFDIR

    cap = 32 * 1024**2
    artifact_identity(artifact)
    need(focused_zip.is_file() and not focused_zip.is_symlink() and
         0 < focused_zip.stat().st_size == artifact["size"] < cap, "focused ZIP size or path differs")
    envelope = "evidence/rpt5-standalone-stencils/"
    members = {"focused-receipt.json", *(envelope + path for path in (
        "ci-payload.json","release-setup.json","release-configure.log","release-build.log","export.log",
        "artifact/source.nwgraph","artifact/standalone.nwp","artifact/standalone.exe",
        "artifact/link-manifest.json","artifact/checker.log","artifact/" + FROZEN_BUILD,"artifact/" + FROZEN_LOADER))}
    ancillary = {"workers/audit.json","workers/junit.xml"}
    parents = {"/".join(path.split("/")[:n]) + "/" for path in members | ancillary
               for n in range(1,len(path.split("/")))}
    with focused_zip.open("rb") as stream:
        need(file_digest(stream,"sha256").hexdigest() == artifact["sha256"], "focused ZIP digest differs from Actions")
        stream.seek(0)
        with ZipFile(stream) as compressed, TemporaryDirectory(prefix="rpt5-focused-receive-") as name:
            root = Path(name)
            seen = set()
            size = 0
            for row in compressed.infolist():
                path = row.filename
                need(path == row.orig_filename and path not in seen and not (row.flag_bits & 1),
                     "duplicate, noncanonical or encrypted focused member")
                seen.add(path)
                mode = S_IFMT(row.external_attr >> 16)
                if row.is_dir():
                    need(path in parents and mode in (0,S_IFDIR) and row.file_size == 0, "unknown focused directory")
                    continue
                need(path in members | ancillary and mode in (0,S_IFREG), "foreign focused member")
                size += row.file_size
                need(size < cap, "focused material exceeds its expanded bound")
                with compressed.open(row) as source:
                    contents = source.read(row.file_size+1)
                    need(len(contents) == row.file_size, "focused member size differs")
                if path in members:
                    target = root / path
                    target.parent.mkdir(parents=True,exist_ok=True)
                    target.write_bytes(contents)
            need(members <= seen, "incomplete standalone evidence ZIP")
            return receive_standalone(root / envelope,root / "focused-receipt.json",expected,artifact,
                                      archive=archive,expires=expires)


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path
    import sys
    sys.path.insert(0,str(ROOT / "tools"))
    parse = argparse.ArgumentParser(description=__doc__)
    modes = parse.add_subparsers(dest="mode",required=True)
    export = modes.add_parser("build")
    export.add_argument("out",type=Path)
    export.add_argument("private",type=Path)
    export.add_argument("tools",type=Path)
    export.add_argument("expires",type=float)
    receive = modes.add_parser("receive")
    receive.add_argument("focused_zip",type=Path)
    receive.add_argument("identity",type=Path)
    receive.add_argument("--archive",type=Path)
    stage = modes.add_parser("stage-ordinary", help="seal the linked Common export for receive-ordinary")
    stage.add_argument("source",type=Path)
    stage.add_argument("exported",type=Path,help="completed NW-05 export directory")
    stage.add_argument("ordinary_zip",type=Path)
    stage.add_argument("source_sha256",help="SHA-256 of the original Git source bytes")
    stage.add_argument("expires",type=float,help="export owner's absolute monotonic deadline")
    ordinary = modes.add_parser("receive-ordinary")
    ordinary.add_argument("ordinary_zip",type=Path)
    ordinary.add_argument("identity",type=Path)
    ordinary.add_argument("--archive",type=Path)
    args = parse.parse_args()
    if args.mode == "build":
        _export_focused(args.out,args.private,args.tools,args.expires)
    elif args.mode == "stage-ordinary":
        stage_ordinary_zip(args.source,args.exported,args.ordinary_zip,
                           source_sha256=args.source_sha256,expires=args.expires)
    elif args.mode == "receive-ordinary":
        limit = 16 * 1024
        need(args.identity.is_file() and not args.identity.is_symlink() and
             0 < args.identity.stat().st_size <= limit, "ordinary standalone identity size or path differs")
        with args.identity.open("rb") as stream:
            authority = stream.read(limit+1)
        need(len(authority) <= limit, "oversized ordinary standalone identity")
        identity = json.loads(authority)
        print(json.dumps(receive_ordinary_zip(args.ordinary_zip,identity,archive=args.archive),sort_keys=True,allow_nan=False))
    else:
        identity = json.loads(args.identity.read_bytes())
        need(set(identity)=={"expected","artifact"}, "wrong standalone handoff schema")
        print(json.dumps(receive_zip(args.focused_zip,identity["expected"],
              identity["artifact"],archive=args.archive),sort_keys=True,allow_nan=False))
