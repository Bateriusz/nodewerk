"""Authenticate and resolve the immutable historical inputs for the R2 batch.

Only pinned archives are read. ZIP member names never become output paths.
The ordinary package reader and retained ownership validator remain authoritative.
This receipt is offline input evidence, not native or physical qualification.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import stat
import subprocess
import sys
import zipfile

import retained_pso_batch as batch

TOOLS = Path(__file__).resolve().parents[1]
REPO = TOOLS.parent
MAX_MEMBERS = 128
MAX_MEMBER = 64 * 1024**2
MAX_EXPANDED = 256 * 1024**2  # Three archives fit R2's combined 1 GiB bound.
PROFILES = {"FHD": ("1080p", [1920, 1080]), "QHD": ("1440p", [2560, 1440]),
            "UHD": ("2160p", [3840, 2160])}
SAMPLES = {"P0": "debris-village-study", "P1": "debris-village-study", "K": "theta"}
TREES = {"P0": "56274e8cb1452dc2fb3ff3e0c9620bbc12a4db99",
         "P1": "81e026c9e08059840a6c116bff354bb4846f8f06",
         "K": "81e026c9e08059840a6c116bff354bb4846f8f06"}
FHD_PACKAGE = {
    "P0": "d99a9a98dcd20f0246c81e631aac20fa1247c7b290571651b726b7ecc37100a3",
    "P1": "9211af4b2bf4a4d6529df7b03edbf2b888cf0a476110755d5c55f25b73972ea0",
    "K": "dd6e67b3d0c039a9043dca707369f0201fa53018be69e988da38affb33968dad",
}


def need(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def git_blob(raw):
    return hashlib.sha1(f"blob {len(raw)}\0".encode("ascii") + raw).hexdigest()


def json_object(raw):
    def unique(pairs):
        value = {}
        for key, item in pairs:
            need(key not in value, "duplicate JSON key")
            value[key] = item
        return value

    def reject(_):
        raise ValueError("nonfinite JSON value")

    value = json.loads(raw, object_pairs_hook=unique, parse_constant=reject)
    need(isinstance(value, dict), "expected JSON object")
    return value


def flat_name(name):
    # These three historical deliveries use only flat source files and three
    # fixed profile directories. Reject Windows aliases before reading data.
    reserved = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
                *(f"lpt{i}" for i in range(1, 10))}
    need(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.+-]+", name)
         and name not in {".", ".."} and not name.endswith(".")
         and name.split(".", 1)[0].casefold() not in reserved,
         "unsafe archive member name")
    return name


def archive_members(raw):
    """Return bounded, ordinary members of the authenticated snapshot in memory."""
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        infos = archive.infolist()
        need(0 < len(infos) <= MAX_MEMBERS, "archive member count outside bound")
        folded = set()
        total = 0
        for info in infos:
            name = info.orig_filename
            parts = name.split("/")
            need(name == info.filename and len(parts) in (1, 2), "unsafe archive path")
            for part in parts:
                flat_name(part)
            need(len(parts) == 1 or parts[0] in {*PROFILES, "source"}, "unknown archive directory")
            need(not info.is_dir() and stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG)
                 and not (info.external_attr & 0x10) and not (info.flag_bits & 1)
                 and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                 "nonordinary or encrypted archive member")
            need(name.casefold() not in folded, "duplicate or case-aliased archive member")
            folded.add(name.casefold())
            total += info.file_size
            need(0 <= info.file_size <= MAX_MEMBER and total <= MAX_EXPANDED, "archive expansion exceeds bound")
        result = {}
        for info in infos:
            with archive.open(info) as stream:
                data = stream.read(info.file_size + 1)
            need(len(data) == info.file_size, "archive member extent differs")
            result[info.filename] = data
        return result


def source_tree(role, repo):
    """Read exact historical Git objects, never a current checkout's graph."""
    pin = batch.ARCHIVES[role]
    prefix = "samples/" + SAMPLES[role] + "/"
    def git(*args):
        return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, timeout=30).stdout
    tree = git("rev-parse", pin.source + "^{tree}").decode("ascii").strip()
    need(tree == TREES[role], "historical Git tree differs")
    sources = {}
    for row in git("ls-tree", "-r", "-z", pin.source, "--", prefix).split(b"\0"):
        if not row:
            continue
        header, path = row.decode("utf-8").split("\t", 1)
        mode, kind, digest = header.split()
        need(mode in ("100644", "100755") and kind == "blob" and path.startswith(prefix),
             "unexpected historical source tree entry")
        flat_name(path[len(prefix):])
        need(path not in sources and re.fullmatch(r"[0-9a-f]{40}", digest), "invalid source Git blob")
        sources[path] = digest
    need(sources, "historical source tree is empty")
    return tree, sources


def verify_members(role, members, tree, sources):
    pin = batch.ARCHIVES[role]
    prefix = "samples/" + SAMPLES[role] + "/"
    receipt = json_object(members["receipt.json"])
    expected = {"version": 1, "role": "production-three-resolution.v1", "state": "unqualified-build-input",
                "repository": "Bateriusz/nodewerk", "source": pin.source, "tree": TREES[role],
                "run": str(pin.run), "attempt": str(pin.attempt)}
    need(tree == TREES[role] and all(type(receipt.get(k)) is type(v) and receipt[k] == v for k, v in expected.items()),
         "historical production receipt identity differs")
    target = receipt["target"]
    need(target["id"] == "sample." + SAMPLES[role] and target["kind"] == "sample"
         and target["graph"] == prefix + SAMPLES[role] + ".nwgraph"
         and target["shipping_role"] == "whole-film-shipping.v1", "wrong historical film role")
    inputs = target["inputs"]
    need(set(inputs) == set(sources), "receipt source inventory differs from historical Git tree")
    names = {"receipt.json", "SHA256.txt", "README.md"}
    for path, digest in sources.items():
        need(path.startswith(prefix), "source outside selected film")
        name = flat_name(path[len(prefix):])
        entry = inputs[path]
        key = "source/" + name
        need(entry["name"] == name and entry["blob"] == digest and key in members
             and git_blob(members[key]) == digest, "historical source Git blob differs")
        names.add(key)
    names.update(f"{profile}/{name}" for profile in PROFILES
                 for name in ("film.nwp", "nodewerk-player.exe", "composition.json"))
    need(set(members) == names, "historical archive member inventory differs")
    actual = {name: sha(members[name]) for name in sorted(names - {"receipt.json"})}
    need(receipt["files"] == actual, "historical receipt member digests differ")
    checksums = "".join(digest + "  " + name + "\n" for name, digest in actual.items()
                        if name != "SHA256.txt").encode("utf-8")
    need(members["SHA256.txt"] == checksums, "historical checksum inventory differs")
    flags = receipt["build_facts"]["effective"]
    need(all(flags.get(k) == v for k, v in {"NW_BUILD_PROFILE": "release",
         "NW05_FROZEN_EMBEDDED_SPECIALIZATION": "OFF", "NW10_COMPACT_PACKAGE": "OFF",
         "NW_FILM_DXR_COMPARISON": "OFF", "NW_ENABLE_DLSS": "OFF"}.items()),
         "historical Common build route differs")
    need(set(receipt["profiles"]) == set(PROFILES), "historical profile inventory differs")
    for profile, (render_profile, extent) in PROFILES.items():
        row = receipt["profiles"][profile]
        report = json_object(members[profile + "/composition.json"])
        package, image = (members[profile + "/" + name] for name in ("film.nwp", "nodewerk-player.exe"))
        need(row["role"] == "whole-film-shipping.v1" and row["extent"] == extent
             and row["shared_build"] == "shared-film-build", "historical profile role differs")
        observed = {"render_profile": render_profile, "render_extent": extent,
                    "package_file": "film.nwp", "package_bytes": len(package), "package_sha256": sha(package),
                    "executable_bytes": len(image), "executable_sha256": sha(image),
                    "ok": True, "success": True, "delivery_state": "whole-film-executable"}
        need(all(report.get(k) == v for k, v in observed.items()), "historical composition receipt differs")
        if profile == "FHD":
            need(sha(package) == FHD_PACKAGE[role], "historical FHD package differs from source handoff")
    return receipt


def load_original(role, metadata, path, repo):
    pin = batch.ARCHIVES[role]
    identity = batch.verify_archive(pin, metadata, path)
    # Authenticate the exact bounded snapshot consumed by the ZIP reader too.
    with path.open("rb") as stream:
        raw = stream.read(pin.size + 1)
    need(len(raw) == pin.size and sha(raw) == pin.sha256, "archive changed after authentication")
    members = archive_members(raw)
    receipt = verify_members(role, members, *source_tree(role, repo))
    return identity, receipt, members


def args(op):
    return tuple((item.type, item.value) for item in op.operands)


def projection(model):
    """Exact ordered root/compute creation projection, not full player INIT."""
    shaders = {s.shader_id: s for s in model.shaders}
    roots = {r.root_signature_id: r for r in model.root_signatures}
    need(len(shaders) == len(model.shaders) and len(roots) == len(model.root_signatures), "duplicate package identity")
    result, created_roots, created_shaders = [], set(), set()
    for ordinal, op in enumerate(model.initialization):
        if op.opcode == "init.create_root_signature":
            values = args(op)
            need(len(values) == 1 and values[0][0] == "root_signature_ref", "invalid root creation operand")
            rid = values[0][1]
            need(rid in roots and rid not in created_roots, "root creation identity differs")
            created_roots.add(rid)
            result.append({"ordinal": ordinal, "op": "root", "root": rid, "root_sha256": sha(roots[rid].blob)})
        elif op.opcode == "init.create_pipeline":
            values = args(op)
            need(tuple(t for t, _ in values) == ("shader_ref", "root_signature_ref"), "invalid compute creation operands")
            sid, rid = (v for _, v in values)
            need(sid in shaders and rid in created_roots and sid not in created_shaders, "compute creation identity differs")
            shader, root = shaders[sid], roots[rid]
            need(shader.root_signature_id == rid and shader.target == "cs_6_0", "compute shader/root pairing differs")
            created_shaders.add(sid)
            result.append({"ordinal": ordinal, "op": "compute", "shader": sid, "root": rid,
                           "entry": shader.entry_point, "target": shader.target, "dxil_sha256": sha(shader.blob),
                           "dxil_bytes": len(shader.blob), "root_sha256": sha(root.blob), "root_bytes": len(root.blob),
                           "group": [shader.thread_group_x, shader.thread_group_y, shader.thread_group_z],
                           "root_dword_cost": root.dword_cost,
                           "root_layout": [[b.usage, b.slot, b.space, b.root_parameter] for b in root.bindings]})
    return result


def retained_roles(model, ownership, sequence):
    """Resolve producer/receiver identities from validated draw and dispatch ownership."""
    need(len(ownership.banks) == 1, "expected one reached retained bank")
    bank = ownership.banks[0]
    roots = {r.root_signature_id: r for r in model.root_signatures}
    creates = {p["shader"]: p for p in sequence if p["op"] == "compute"}
    outputs = {}
    for row in bank.rows:
        if row.phase == 0 and row.role == 0:
            key = row.image
        elif row.phase == 1 and row.role == 1:
            key = "receiver"
        else:
            continue
        pair = (row.vertex, row.index)
        need(pair == outputs.setdefault(key, pair), "ambiguous retained output ownership")
    need(set(outputs) in ({0, "receiver"}, {0, 1, "receiver"}), "unexpected retained role inventory")
    result = {}
    for ordinal, op in enumerate(model.initialization):
        if op.opcode != "init.dispatch" or ordinal not in ownership.init_indices:
            continue
        values = args(op)
        if tuple(t for t, _ in values) != ("u32", "u32", "u32", "shader_ref"):
            continue
        sid = values[-1][1]
        if sid not in bank.shaders or sid not in creates:
            continue
        p = creates[sid]
        rid = p["root"]
        root = roots[rid]
        count = len(root.bindings)
        if count not in (2, 3) or ordinal < count + 1 or rid not in bank.roots:
            continue
        start = ordinal - count - 1
        begin = model.initialization[start]
        if begin.opcode != "init.set_root_signature" or args(begin) != (("root_signature_ref", rid),):
            continue
        tables = model.initialization[start + 1:ordinal]
        table_args = [args(table) for table in tables]
        if any(table.opcode != "init.set_descriptor_table" or len(a) != 3
               or a[:2] != (("u32", i), ("string", "cbv_srv_uav")) or a[2][0] != "resource_ref"
               for i, (table, a) in enumerate(zip(tables, table_args, strict=True))):
            continue
        resources = tuple(a[2][1] for a in table_args)
        for key, pair in outputs.items():
            expected_count = 3 if key == "receiver" else 2
            if count != expected_count or resources[:2] != pair:
                continue
            need(key not in result and all(ownership.binds(rid, i, r) for i, r in enumerate(resources)),
                 "retained role binding differs")
            need(p["entry"] == ("RetainedReceiverCS" if key == "receiver" else "RetainedProducerCS")
                 and p["group"] == [64, 1, 1], "retained role shader differs")
            result[key] = dict(p, dispatch_ordinal=ordinal, dispatch=[v for _, v in values[:3]], resources=list(resources))
    need(set(result) == set(outputs), "retained dispatch ownership incomplete")
    return {"receiver" if k == "receiver" else "G" + str(k + 1): v for k, v in result.items()}


def instruction_digest(op):
    # Match the diagnostic native reader's typed operand encoding. These
    # historical INIT contracts use only u32, references and string values.
    types={"u32":1,"string":5,"resource_ref":7,"shader_ref":8,"root_signature_ref":9}
    raw=bytearray(b"NW191-INIT-v1;")
    for kind,value in args(op):
        raw.extend(str(types[kind]).encode("ascii")+b":")
        if kind=="string":
            encoded=value.encode("utf-8")
            raw.extend(str(len(encoded)).encode("ascii")+b":"+encoded)
        else:
            need(type(value) is int and 0<=value<2**32,"invalid INIT operand")
            raw.extend(str(value).encode("ascii"))
        raw.extend(b";")
    return sha(raw)


def context_setup_plan(model):
    """Indispensable setup conditions, derived from admitted package metadata."""
    usages={r.usage for r in model.resources}
    init={op.opcode for op in model.initialization}
    return {"present":any(op.opcode=="frame.present" for op in model.frame),
            "cue":bool(model.frame and model.frame[0].opcode=="frame.select_cue"),
            "sampler":"sampler" in usages,
            "package_rtv":bool(usages&{"rtv","rtv_srv"}),
            "package_dsv":bool(usages&{"dsv","dsv_srv"}),
            "upload":bool(init&{"init.upload_resource","init.upload_history_state"}) or bool(model.history),
            "resource_ids":[r.resource_id for r in model.resources]}


# Numeric D3D12_RESOURCE_DIMENSION, DXGI_FORMAT, resource flags and
# layout values are fixed by the native Common and placed-resource contracts.
# The decoded historical package, not the native trace, supplies the inputs.
CONTEXT_COMMON_FORMATS={"DXGI_FORMAT_R8G8B8A8_UNORM":28,"DXGI_FORMAT_R32G32B32A32_FLOAT":2,
                        "DXGI_FORMAT_R32_UINT":42,"DXGI_FORMAT_D32_FLOAT":40}
CONTEXT_PLACED_FORMATS={**CONTEXT_COMMON_FORMATS,"DXGI_FORMAT_B8G8R8A8_UNORM":87,"DXGI_FORMAT_R8_UNORM":61,
                        "DXGI_FORMAT_R16_FLOAT":54,"DXGI_FORMAT_R16G16_FLOAT":34,"DXGI_FORMAT_R16G16B16A16_FLOAT":10,
                        "DXGI_FORMAT_R32_FLOAT":41,"DXGI_FORMAT_R32G32_FLOAT":16,"DXGI_FORMAT_R32G32B32_FLOAT":6,
                        "DXGI_FORMAT_R10G10B10A2_UNORM":24,"DXGI_FORMAT_R11G11B10_FLOAT":26,
                        "DXGI_FORMAT_D24_UNORM_S8_UINT":45}


def context_resource(resource):
    row={"id":resource.resource_id,"sampler":resource.usage=="sampler"}
    if row["sampler"]:return row
    flags=4 if resource.usage in ("uav","uav_srv") else 1 if resource.usage in ("rtv","rtv_srv") else 2 if resource.usage in ("dsv","dsv_srv") else 0
    if resource.kind=="buffer":
        desc=dict(dimension=1,width=resource.size_bytes,height=1,depth_or_array=1,mips=1,format=0,flags=flags,layout=1)
    else:
        need(resource.kind in ("texture2d","texture3d"),"unknown Common context resource kind")
        fmt=39 if resource.usage=="dsv_srv" else CONTEXT_COMMON_FORMATS.get(resource.format,0)
        desc=dict(dimension=3 if resource.kind=="texture2d" else 4,width=resource.width,height=resource.height,
                  depth_or_array=resource.array_size if resource.kind=="texture2d" else resource.depth,
                  mips=resource.mip_levels,format=fmt,flags=flags,layout=0)
    # The actual placed helper has a wider closed DXGI map; distinguish it
    # rather than treating the committed projection as observed GPU input.
    placed=None
    if resource.usage not in ("readback","upload"):
        placed=dict(desc)
        if resource.kind!="buffer":
            placed["format"]=39 if resource.usage=="dsv_srv" else CONTEXT_PLACED_FORMATS.get(resource.format,0)
    row.update(committed=desc,placed=placed)
    return row


def context_plan(model):
    """Expected full stock INIT prefix from the independently admitted package."""
    import nwp_retained
    shaders={s.shader_id:s for s in model.shaders}
    roots={r.root_signature_id:r for r in model.root_signatures}
    resources={r.resource_id:r for r in model.resources}
    rows=[];retained_open=False
    def payload(ordinal,operation,id_,rid,raw):
        return dict(event="payload",ordinal=ordinal,operation=operation,id=id_,root=rid,bytes=len(raw),sha256=sha(raw))
    for ordinal,op in enumerate(model.initialization):
        name=op.opcode
        values=[v for _,v in args(op)]
        flush=retained_open and name not in nwp_retained.INIT_GRAPHICS
        if flush:retained_open=False
        row=dict(ordinal=ordinal,operation=name,sha256=instruction_digest(op),
                 operands=[v if type(v) is int else 0 for v in values[:3]],payloads=[],resource=None,retained_flush=flush)
        row["operands"]=(row["operands"]+[0,0,0])[:3]
        if name=="init.create_root_signature":
            rid=values[0]
            row["payloads"]=[payload(ordinal,"root",rid,rid,roots[rid].blob)]
        elif name=="init.create_pipeline":
            sid,rid=values
            row["payloads"]=[payload(ordinal,"compute",sid,rid,shaders[sid].blob)]
            row["target"]=shaders[sid].target
        elif name in ("init.create_graphics_pipeline","init.create_graphics_pipeline_state"):
            vs,ps,rid=values[:3]
            row["payloads"]=[payload(ordinal,"vertex",vs,rid,shaders[vs].blob),
                             payload(ordinal,"pixel",ps,rid,shaders[ps].blob)]
        elif name=="init.create_resource":
            res=resources[values[0]]
            row["resource"]=context_resource(res)
        elif name=="init.set_render_targets":
            retained_open=True
        rows.append(row)
    return {"instructions":rows,"tail_retained_flush":retained_open,"setup":context_setup_plan(model)}


def inspect_profile(role, profile, members):
    # Reuse the production decoder and ownership validation, not a local wire parser.
    if str(TOOLS) not in sys.path:
        sys.path.insert(0, str(TOOLS))
    import film_pe
    import nwp_package as nwp
    import nwp_retained
    package = members[profile + "/film.nwp"]
    image = members[profile + "/nodewerk-player.exe"]
    need(film_pe.embedded_package(image) == package, "PE embedded package differs")
    model = nwp.decode_package(package, allow_dev=False)
    need(model.capability.profile_id == nwp.COMMON_PROFILE_ID
         and model.capability.requirements_digest == nwp.COMMON_REQUIREMENTS_DIGEST, "not the original Common package")
    sequence = projection(model)
    if role == "K":
        first = next(p for p in sequence if p["op"] == "compute")
        need((first["ordinal"], first["shader"], first["root"]) == (27, 1, 1)
             and first["dxil_sha256"] == "703a6ead24c6fde86ca9522c93fce2f7eaac05ce3d8834b4044276c58deae03e"
             and first["root_sha256"] == "5aabc7740bfddec319a015bd1e7258f8c39665c503bda65ce0c5d4dc8e4d18b5",
             "Theta control identity differs")
        roles = {"K": first}
    else:
        roles = retained_roles(model, nwp_retained.parse_ownership(model), sequence)
        need(set(roles) == ({"G1", "receiver"} if role == "P0" else {"G1", "G2", "receiver"}),
             "original producer inventory differs")
        if profile == "FHD":
            red = roles["G1"]
            expected = (200, 85, 396) if role == "P0" else (265, 112, 607)
            need((red["ordinal"], red["shader"], red["dispatch_ordinal"]) == expected and red["root"] == 2
                 and red["dxil_bytes"] == 68448 and red["root_bytes"] == 148
                 and red["dxil_sha256"] == batch.RED_DXIL_SHA and red["root_sha256"] == batch.RED_ROOT_SHA
                 and red["dispatch"] == [121, 1, 1], "historical failing PSO differs")
            if role == "P1":
                clothing = roles["G2"]
                need((clothing["ordinal"], clothing["shader"], clothing["root"], clothing["dispatch_ordinal"]) == (276, 123, 6, 699)
                     and clothing["dxil_sha256"] == "cf03f4298508bbb60913706216bc99171ea0bf7d04be54e2e28022d24cb95d7f"
                     and clothing["dispatch"] == [441, 1, 1], "original clothing PSO differs")
    row={"package_sha256": sha(package), "pe_sha256": sha(image), "init_count": len(model.initialization),
         "roles": roles, "projection": sequence}
    if role in ("P0","P1") and profile=="FHD":row["context_plan"]=context_plan(model)
    return model,row


def same_pair(a, b):
    # Compare exact payload identities, not relocated IDs or extent labels.
    return all(a[k] == b[k] for k in ("dxil_sha256", "dxil_bytes", "root_sha256", "root_bytes", "target", "entry", "group", "root_dword_cost", "root_layout"))


def stage_originals(directory, output, repo=REPO):
    """Stage fixed role paths and content-addressed inputs only after validation."""
    need(not output.exists() and not output.is_symlink() and output.parent.resolve() == output.parent.absolute(),
         "new ordinary staging directory required")
    output.mkdir()
    receipt = {"kind": "offline-original-inputs-not-qualification", "archives": {}, "profiles": {}, "extent_roles": {}, "files": {}}
    def put(name, data):
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            need(not path.is_symlink() and path.read_bytes() == data, "content-addressed payload differs")
        else:
            with path.open("xb") as stream:
                stream.write(data)
        receipt["files"][name] = sha(data)
    for role in batch.ARCHIVES:
        identity, original, members = load_original(role, json_object((directory / (role + ".json")).read_bytes()),
                                                   directory / (role + ".zip"), repo)
        receipt["archives"][role] = dict(identity, build_facts=original["build_facts"], tree=original["tree"])
        for profile in (PROFILES if role == "P1" else ("FHD",)):
            model, row = inspect_profile(role, profile, members)
            prefix = role + "/" + profile
            receipt["profiles"][prefix] = row
            put(prefix + "/film.nwp", members[profile + "/film.nwp"])
            if role in ("P0", "P1") and profile == "FHD":
                put(prefix + "/nodewerk-player.exe", members[profile + "/nodewerk-player.exe"])
            roots = {r.root_signature_id: r for r in model.root_signatures}
            shaders = {s.shader_id: s for s in model.shaders}
            wanted = row["projection"] if role in ("P0", "P1") and profile == "FHD" else row["roles"].values()
            for item in wanted:
                put("blobs/" + item["root_sha256"] + ".root", roots[item["root"]].blob)
                if item["op"] == "compute":
                    put("blobs/" + item["dxil_sha256"] + ".dxil", shaders[item["shader"]].blob)
            if role == "K" or profile != "FHD":
                del row["projection"]  # Only the two original FHD sequences are staged.
    f0, f1 = (receipt["profiles"][role + "/FHD"]["roles"]["G1"] for role in ("P0", "P1"))
    need(same_pair(f0, f1), "historical red pairs differ")
    for i, (profile, producer) in enumerate(((p, g) for p in ("QHD", "UHD") for g in ("G1", "G2")), 1):
        base = receipt["profiles"]["P1/FHD"]["roles"][producer]
        other = receipt["profiles"]["P1/" + profile]["roles"][producer]
        receipt["extent_roles"][f"E{i:02d}"] = {"baseline": base, "candidate": other,
            "status": "ALIAS_BYTE_EQUAL" if same_pair(base, other) else "REQUIRES_EXECUTION"}
    with (output / "original-inputs.json").open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(receipt, stream, sort_keys=True, indent=2, allow_nan=False)
        stream.write("\n")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    stage_originals(args.archives, args.output)


if __name__ == "__main__":
    main()
