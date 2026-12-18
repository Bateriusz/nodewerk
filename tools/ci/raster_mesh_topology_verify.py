"""Independent sealed-program replay for the immutable RPT5 final topology."""
import re
import time
from contextlib import nullcontext
from hashlib import sha256

import nwp_raster_mesh_topology as wire
from solid_surface_shader_verify import ARCHIVE_SHA256

ROLE = wire.TYPE
FORMAT = "nodewerk.raster-mesh-topology-replay"
HEX = re.compile(r"[0-9a-f]{64}")
OWNER_FIELDS = {"owner", "position", "vertex", "index", "root", "shader", "init", "groups", "normal_mode",
                "parameter_sha256", "table_sha256"}
DIGEST_FIELDS = {"parameter_sha256", "table_sha256", "hlsl_sha256", "windows_dxil_sha256",
                 "linux_dxil_sha256", "canonical_ir_sha256"}


def need(condition, reason):
    if not condition:
        raise ValueError("mesh topology replay: " + reason)


def validate_receipt(proof, *, mode=None, extent=None, binding=None):
    need(type(proof) is dict and set(proof) == {"format","version","mode","extent","binding","compiler",
        "verifier_archive","records","matched_slots","distinct_compiles"} and proof["format"] == FORMAT
        and type(proof["version"]) is int and proof["version"] == 1
        and proof["mode"] in ("linked","standalone") and proof["mode"] == (mode or proof["mode"])
        and type(proof["extent"]) is list and len(proof["extent"]) == 2
        and all(type(x) is int and x > 0 for x in proof["extent"]) and
        (extent is None or list(extent) == proof["extent"])
        and proof["compiler"] == "1.8.2407.7" and proof["verifier_archive"] == ARCHIVE_SHA256
        and type(proof["binding"]) is dict and bool(proof["binding"]) and
        (binding is None or all(proof["binding"].get(k) == v for k,v in binding.items())),
        "unbound receipt format, extent or archive")
    rows = proof["records"]
    need(type(rows) is list and rows and type(proof["matched_slots"]) is int and proof["matched_slots"] == len(rows)
         and type(proof["distinct_compiles"]) is int and 0 < proof["distinct_compiles"] <= len(rows),
         "incomplete verified topology inventory")
    for row in rows:
        need(type(row) is dict and set(row) == OWNER_FIELDS | DIGEST_FIELDS and
             all(type(row[k]) is int and row[k] >= (0 if k in ("init","normal_mode") else 1)
                 for k in OWNER_FIELDS - DIGEST_FIELDS) and row["normal_mode"] in (0,1) and
             all(type(row[k]) is str and HEX.fullmatch(row[k]) for k in DIGEST_FIELDS), "invalid topology record")
    need([row["owner"] for row in rows] == sorted(set(row["owner"] for row in rows))
         and len({row["root"] for row in rows}) == len(rows) and len({row["shader"] for row in rows}) == len(rows),
         "reused topology owner, root or shader")
    return proof


def shape(row, resources):
    p, v, i = (resources[row[key]] for key in ("position", "vertex", "index"))
    return (p.binding_slot,p.size_bytes//12,v.size_bytes//32,i.size_bytes//4,row["normal_mode"])


def verify_programs(model, *, resources, parameters, roots, initialization, shaders, extent,
                    mode, binding, archive=None, expires=None, replay=None, tooling=None):
    expected = wire.fingerprints(parameters, roots, initialization)
    actual = wire.fingerprints(model.parameters, model.root_signatures, model.initialization)
    expected_ids = {row["shader"] for row in expected}
    need(expected == actual and expected_ids == {sid for sid, code in shaders.items() if code.entry_point == wire.ENTRY}
         and expected_ids == {s.shader_id for s in model.shaders if s.entry_point == wire.ENTRY},
         "root, upload, shader slots or source table bytes differ")
    if not expected:
        return None
    need(mode in ("linked","standalone") and type(binding) is dict and bool(binding)
         and model.capability.toolchain_dxc_version == "1.8.2407.7"
         and model.capability.toolchain_identity == "dxc:1.8.2407.7", "missing sealed Windows DXC or artifact authority")
    sealed = {shader.shader_id: shader for shader in model.shaders}
    resources = {resource.resource_id:resource for resource in resources}
    actual_resources = {resource.resource_id:resource for resource in model.resources}
    source_roots = {root.root_signature_id:root for root in roots}
    actual_roots = {root.root_signature_id:root for root in model.root_signatures}
    commands = []
    for row in expected:
        sid = row["shader"]
        code, actual_shader = shaders[sid], sealed[sid]
        required = (wire.ENTRY, "cs_6_0", wire.INIT, (64,1,1))
        need(actual_shader.root_signature_id == row["root"] and source_roots[row["root"]] == actual_roots[row["root"]] and
             all(resources[row[key]] == actual_resources[row[key]] for key in ("owner","position","vertex","index")) and
             (code.entry_point,code.target,code.family,code.thread_group) == required ==
             (actual_shader.entry_point,actual_shader.target,actual_shader.family,
              (actual_shader.thread_group_x,actual_shader.thread_group_y,actual_shader.thread_group_z)),
             "sealed topology root, descriptor domain or shader role differs")
        commands.append((row,code,actual_shader,shape(row,resources)))
    from raster_shader_verify import RasterShaderReplay
    from solid_surface_shader_verify import SolidSurfaceReplay
    records = []
    with (nullcontext(tooling) if tooling is not None else SolidSurfaceReplay(archive=archive, expires=expires)) as tools:
        active = RasterShaderReplay(tools) if replay is None else replay
        baseline = (tools.checked_slots,tools.compile_count)
        for row,code,actual_shader,mesh_shape in commands:
            need(expires is None or time.monotonic() < expires,"verification deadline expired")
            verified = active.verify(hlsl=code.hlsl, slot=row["shader"], actual_dxil=actual_shader.blob,
                                     entry_point=code.entry_point,target=code.target,thread_group=code.thread_group,
                                     family=code.family,mesh_shape=mesh_shape)
            need(verified["windows_dxil_sha256"] == sha256(actual_shader.blob).hexdigest(),
                 "closed slot was not verified as actual bytes")
            records.append({**row,"hlsl_sha256":code.hlsl_sha256,**verified})
        distinct = len({(code.hlsl_sha256,mesh_shape) for _,code,_,mesh_shape in commands})
        need(tools.checked_slots-baseline[0] == len(records) and (
            replay is not None or tools.compile_count-baseline[1] == distinct), "unobserved actual topology slot")
    return validate_receipt({"format":FORMAT,"version":1,"mode":mode,"extent":list(extent),
        "binding":binding,"compiler":"1.8.2407.7","verifier_archive":ARCHIVE_SHA256,
        "records":records,"matched_slots":len(records),"distinct_compiles":distinct}, extent=extent, binding=binding)
