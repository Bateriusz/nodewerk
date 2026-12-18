"""Re-lower the two-group packages and check every delivered shader slot."""

from collections import Counter
from dataclasses import replace
from hashlib import sha256

import nw03_compiler as compiler
import nw05_optimizer as optimizer
import nw06_retained as retained
import nwp_package as nwp
import nwp_retained
from production_distribution import pinned_dxc_version
from raster_shader_verify import layout, program, role_contract
from start004_projection_native import require_role_bytes, windows_role


FLAGS = ("-HV", "2021", "-O2", "-Qstrip_reflect", "-Qstrip_debug")
DXC_FILES = ("dxc.exe", "dxcompiler.dll", "dxil.dll")
COUNTS = {"neutral": (78, 37), "edited": (78, 37), "source": (89, 48)}


def require(condition, reason):
    if not condition:
        raise ValueError("two-group package: " + reason)


def digest(raw):
    return sha256(raw).hexdigest()


def shader_key(shader, toolchain):
    return (shader.hlsl.encode("utf-8"), shader.entry_point, shader.target, shader.family,
            shader.thread_group, FLAGS, toolchain["dxc_banner"],
            tuple(toolchain["files"][name]["sha256"] for name in DXC_FILES))


def source_package(source, raw, extent, mode):
    document = compiler.load_graph(source)
    identity = document.semantic_identity()
    require(not identity.is_test, "canonical source digest required")
    optimized = optimizer.optimize_graph(document)
    materialized = optimized.materialize_document(apply_accepted_fusions=False)
    scene = retained.read(materialized)
    leaf = retained.lower_program(materialized, extent)
    model = nwp.decode_package(raw, allow_dev=False)
    banks = nwp_retained.parse_ownership(model).banks
    require((scene.width, scene.height) == extent and model.flags == 1
            and model.capability.profile_id == nwp.COMMON_PROFILE_ID and not model.capability.optional_profile_id
            and len(banks) == 1
            and banks[0].version == 6 and len(model.resources) == 49 and len(model.root_signatures) == 12,
            "wrong exact source, Common package, or RDL6 ownership")
    shader_count, init_count = COUNTS[mode]
    require(len(model.shaders) == len(leaf.shaders) == shader_count and
            sum(op.opcode == "init.dispatch" for op in model.initialization) == init_count,
            "wrong exact shader or INIT inventory")
    version = pinned_dxc_version(model.capability)
    rows = []
    for actual, expected in zip(model.shaders, leaf.shaders, strict=True):
        source_shader = expected.generated
        role_contract(source_shader.entry_point, source_shader.target,
                      source_shader.thread_group, source_shader.family)
        require(actual == nwp.ShaderRecord(expected.shader_id, source_shader.entry_point,
                source_shader.target, actual.blob, expected.root_signature_id,
                source_shader.family, *source_shader.thread_group), "delivered role ownership differs")
        rows.append({"shader_id": expected.shader_id, "entry_point": source_shader.entry_point,
                     "target": source_shader.target, "family": source_shader.family,
                     "hlsl_sha256": digest(source_shader.hlsl.encode("utf-8")), "blob": actual.blob,
                     "measured_dxc_version": version})
    expected = retained.build_package(materialized, rows, extent, semantic_digest=optimized.ir_sha256(),
                                      allow_test_payloads=False)
    require(nwp.encode_package(expected) == raw, "actual package differs from the independently lowered source")
    return model, leaf.shaders, identity.digest


def dumped_program(shader, expected, raw_dump):
    _, container_identity = layout(expected, shader.target)
    dumped = raw_dump.replace(b"\r\n", b"\n")
    return program(dumped, "windows", container_identity, entry=shader.entry_point,
                   target=shader.target, group=shader.thread_group, family=shader.family)


def compare_roles(packages, directory, toolchain, *, produce=None):
    """Share only freshly compiled expected authority, never an actual slot."""
    cache, inventory, slots = {}, {}, []
    for mode, (model, expected_roles, _) in packages.items():
        rows = inventory[mode] = []
        for actual, expected in zip(model.shaders, expected_roles, strict=True):
            source = expected.generated
            key = shader_key(source, toolchain)
            if key not in cache:
                token = f"{len(cache):03d}"
                checked = produce(source, actual.blob, token) if produce is not None else None
                expected_blob = (directory / (token + ".dxil")).read_bytes()
                if checked is None:
                    raw_dump = (directory / (token + ".ll")).read_bytes()
                    checked = digest(dumped_program(source, expected_blob, raw_dump))
                cache[key] = (token, expected_blob, checked)
            token, blob, ir_digest = cache[key]
            require_role_bytes(blob, actual.blob)
            slots.append((mode, actual, key))
            rows.append({"shader_id": actual.shader_id, "root_signature_id": actual.root_signature_id,
                         "expected_role": token, "entry": source.entry_point, "target": source.target,
                         "family": source.family, "group": list(source.thread_group),
                         "hlsl_sha256": digest(key[0]), "windows_dxil_sha256": digest(blob),
                         "checked_ir_sha256": ir_digest})
    exact_members = {f"{index:03d}.{suffix}" for index in range(len(cache)) for suffix in ("dxil", "ll")}
    require({p.name for p in directory.iterdir()} == exact_members, "wrong expected shader evidence inventory")
    return {"slots": inventory, "expected_compiles": len(cache), "typed_dumps": len(cache),
            "comparisons": len(slots), "cache_hits": len(slots) - len(cache),
            "negatives": compare_donors(packages, slots, cache)}


def capture_expected_role(source, actual, token, directory, scratch, dxc, command):
    work = scratch / token
    observed = windows_role(source, actual, "role", work, dxc, run=command)
    raw = (work / "role.dxil").read_bytes()
    raw_dump = (work / "dump.txt").read_bytes().replace(b"\r\n", b"\n").split(b"\n", 1)[1]
    require(digest(raw) == observed["windows_dxil_sha256"], "expected shader changed after comparison")
    (directory / (token + ".dxil")).write_bytes(raw)
    (directory / (token + ".ll")).write_bytes(raw_dump)
    return observed["checked_ir_sha256"]


def compare_donors(packages, slots, cache):
    """Reject same-stage resealed substitutions, including cache-hit slots."""
    counts = Counter(key for _, _, key in slots)

    def candidates(repeated):
        for mode, actual, key in slots:
            if repeated and counts[key] < 2:
                continue
            if not repeated and (mode != "edited" or actual.entry_point != "RetainedImageWorkCS"):
                continue
            for donor_mode, donor, donor_key in slots:
                if key[1:5] == donor_key[1:5] and actual.blob != donor.blob:
                    yield mode, actual, key, donor_mode, donor

    negatives = {}
    for label, repeated in (("same-stage-edited-donor", False), ("repeated-key-donor", True)):
        selected = next(candidates(repeated), None)
        require(selected is not None, "no discriminating ordinary donor: " + label)
        mode, actual, key, donor_mode, donor = selected
        model, _, _ = packages[mode]
        changed = replace(model, shaders=[
            replace(row, blob=donor.blob) if row.shader_id == actual.shader_id else row for row in model.shaders])
        resealed = nwp.decode_package(nwp.encode_package(changed), allow_dev=False)
        substituted = next(row.blob for row in resealed.shaders if row.shader_id == actual.shader_id)
        try:
            require_role_bytes(cache[key][1], substituted)
        except ValueError:
            negatives[label] = {"mode": mode, "shader_id": actual.shader_id,
                                "donor_mode": donor_mode, "donor_shader_id": donor.shader_id,
                                "expected_dxil_sha256": digest(actual.blob), "donor_dxil_sha256": digest(substituted)}
        else:
            raise ValueError("two-group package: resealed ordinary donor passed: " + label)
    return negatives
