"""Source-selected raw RDL4 programs in a delivered whole-film package."""
from dataclasses import replace
from hashlib import sha256
import struct
import time


def require(ok, reason):
    if not ok:
        raise ValueError("sampled geometry replay: " + reason)


def expected_key(code):
    return code.hlsl, code.entry_point, code.target, code.family, tuple(code.thread_group)


def compare_role(replay, code, row):
    """Check one actual occurrence, even on hits in the expected compiler cache."""
    require((code.entry_point, code.target, code.family, *code.thread_group) ==
            (row.entry_point, row.target, row.family, row.thread_group_x, row.thread_group_y, row.thread_group_z),
            "actual shader descriptor differs")
    return replay.verify(hlsl=code.hlsl, slot=row.shader_id, actual_dxil=row.blob, entry_point=code.entry_point,
                         target=code.target, thread_group=code.thread_group, family=code.family)


def demands(document, film, model, lowered, extent):
    """Pair each unique source, including all returns, to exactly one relocated bank."""
    import nw06_retained as retained
    import nw20_whole_film as whole
    import nwp_retained
    from release_sample_delivery import raster_program_rows

    selected = {}
    for cue, child in whole.raster_inputs(film).items():
        if any(n.operator_id == "nw.render.retained_passes" and n.version == "9.0.0"
               for n in child.nodes.values()):
            source = film.clips[cue].graph
            selected.setdefault(source, (child, []))[1].append(cue)
    if not selected:
        return []
    rows = raster_program_rows(document, film, model, lowered)
    owners = {struct.unpack_from("<I", p.value, 16)[0] for p in model.parameters
              if p.type == "retained_geometry_recipe_v1"}
    banks = {b.table:b for b in nwp_retained.parse_ownership(model).banks if b.version == 4 and b.table in owners}
    require(len(banks) == len(selected), "raw RDL4 bank count differs from the source")
    result = []
    for source, (doc, cues) in selected.items():
        leaf = retained.lower_program(doc, extent=extent)
        for cue in cues:
            c = film.clips[cue]
            require(0 <= c.local_start < c.local_start + c.end - c.start <= leaf.duration, "cue clock outside source")
        occurrences = [[cue, sha256(source.encode()).hexdigest()] for cue in cues]
        slots = [row["slot"] for row in rows if row["occurrences"] == occurrences]
        matches = [b for b in banks.values() if set(slots) == set(b.shaders)]
        require(len(matches) == 1 and len(slots) == len(leaf.shaders), "incomplete source bank occurrences")
        bank = banks.pop(matches[0].table)
        require((bank.width, bank.height) == extent and len(bank.roots) == len(leaf.roots),
                "bank extent or root count differs from source")
        root_map = {r.root_signature_id:i for r,i in zip(leaf.roots, sorted(bank.roots), strict=True)}
        for slot, local in zip(slots, leaf.shaders, strict=True):
            row = model.shaders[slot-1]
            code = local.generated
            linked = lowered[5][slot-1]
            require(row.shader_id == slot and row.root_signature_id == root_map[local.root_signature_id] and
                    linked == replace(code, specialization_id=f"cue_{cues[0]:02d}.{code.specialization_id}"),
                    "wrong relocation or linked source program")
            result.append((bank.table, occurrences, local.shader_id, code, row))
    require(not banks, "foreign raw RDL4 owner")
    return result


def verify_programs(document, film, model, lowered, extent, *, archive=None, remaining=900):
    start = time.monotonic()
    from solid_surface_shader_verify import SolidSurfaceReplay
    from raster_shader_verify import RasterShaderReplay

    selected = demands(document, film, model, lowered, extent)
    if not selected:
        return None
    require(model.capability.toolchain_dxc_version == "1.8.2407.7"
            and model.capability.toolchain_identity == "dxc:1.8.2407.7", "unverified Windows DXC")
    cache, records = {}, []
    with SolidSurfaceReplay(archive=archive, expires=start + remaining) as tooling:
        replay = RasterShaderReplay(tooling)
        for table, occurrences, local_slot, code, row in selected:
            require(time.monotonic() - start < remaining, "three-profile verification budget exceeded")
            ordinal = cache.setdefault(expected_key(code), len(cache))
            checked = compare_role(replay, code, row)
            records.append(dict(slot=row.shader_id, local_slot=local_slot, root=row.root_signature_id,
                                entry=code.entry_point, family=code.family, target=code.target,
                                group=list(code.thread_group), table=table, occurrences=occurrences,
                                hlsl_sha256=code.hlsl_sha256, expected_program=ordinal, **checked))
        metrics = tooling.metrics()
    elapsed = time.monotonic() - start
    require(elapsed <= remaining, "three-profile verification budget exceeded")
    require(metrics["distinct_compiles"] == len(cache) and metrics["matched_slots"] == len(records),
            "fresh compile or actual comparison count differs")
    return dict(extent=list(extent), source=film.digest, records=records, metrics=metrics, seconds=elapsed)
