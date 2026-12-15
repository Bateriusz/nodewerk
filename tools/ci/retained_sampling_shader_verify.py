"""Source-selected raw RDL4 and retained composition programs in delivered films.

Both exact consumer versions use one existing retained replay owner/cache and
the same aggregate allowance. Every actual slot is checked on cache hits.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import time


def require(ok, reason):
    if not ok:
        raise ValueError("sampled geometry replay: " + reason)


_SAMPLED_ACCOUNT = ContextVar("production_sampled_account", default=None)
SAMPLED_ALLOWANCE = 900


def sampled_usage(paths, *, now=None):
    """Sum consumed wall-seconds of all retained replay phases, including active ones."""
    rows = []
    for path in paths:
        try:
            row = json.loads(Path(path).read_bytes())
        except FileNotFoundError:
            continue
        require(set(row) == {"start", "end"} and
                type(row["start"]) in (int, float) and math.isfinite(row["start"]) and
                (row["end"] is None or type(row["end"]) in (int, float)
                 and math.isfinite(row["end"])), "invalid sampled budget receipt")
        rows.append(row)
    now = time.monotonic() if now is None else now
    total, active = 0.0, False
    for row in rows:
        stop = now if row["end"] is None else row["end"]
        require(0 <= row["start"] <= stop <= now, "invalid sampled budget clock")
        active |= row["end"] is None
        total += stop - row["start"]
    return total, active


def check_sampled_usage(paths, *, allowance=SAMPLED_ALLOWANCE):
    spent, active = sampled_usage(paths)
    require(spent <= allowance and (not active or spent < allowance),
            "three-profile verification budget exceeded")
    return allowance - spent


@contextmanager
def account_sampled_replay(path, peers):
    token = _SAMPLED_ACCOUNT.set((Path(path), tuple(Path(p) for p in peers)))
    try:
        yield
    finally:
        _SAMPLED_ACCOUNT.reset(token)


def _record_sampling(path, start, end):
    pending = path.with_suffix(".pending")
    pending.write_text(json.dumps({"start": start, "end": end}, allow_nan=False),
                       encoding="utf-8")
    pending.replace(path)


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
        consumers = [n for n in child.nodes.values() if n.operator_id == "nw.render.retained_passes"
                     and n.version in ("9.0.0", "12.0.0", "13.0.0", "14.0.0", "15.0.0", "16.0.0")]
        if consumers:
            require(len(consumers) == 1, "multiple retained replay consumers")
            source = film.clips[cue].graph
            version = {"9.0.0": 4, "12.0.0": 8, "13.0.0": 9, "14.0.0": 10, "15.0.0": 11, "16.0.0": 12}[consumers[0].version]
            selected.setdefault(source, (child, [], version))[1].append(cue)
    if not selected:
        return []
    rows = raster_program_rows(document, film, model, lowered)
    owners = {struct.unpack_from("<I", p.value, 16)[0] for p in model.parameters
              if p.type in nwp_retained.RECIPE_TYPES}
    owners.update(struct.unpack_from("<I", p.value, 8)[0] for p in model.parameters
                  if p.type in nwp_retained.SHELL_IMAGE_TYPES)
    owners.update(struct.unpack_from("<I",p.value,8)[0] for p in model.parameters
                  if p.type in nwp_retained.V12_RECIPE_TYPES)
    banks = {b.table:b for b in nwp_retained.parse_ownership(model).banks if b.version in (4,8,9,10,11,12) and b.table in owners}
    require(len(banks) == len(selected), "source-selected retained bank count differs from the source")
    result = []
    for source, (doc, cues, version) in selected.items():
        leaf = retained.lower_program(doc, extent=extent)
        for cue in cues:
            c = film.clips[cue]
            require(0 <= c.local_start < c.local_start + c.end - c.start <= leaf.duration, "cue clock outside source")
        occurrences = [[cue, sha256(source.encode()).hexdigest()] for cue in cues]
        slots = [row["slot"] for row in rows if row["occurrences"] == occurrences]
        matches = [b for b in banks.values() if set(slots) == set(b.shaders)]
        require(len(matches) == 1 and len(slots) == len(leaf.shaders), "incomplete source bank occurrences")
        bank = banks.pop(matches[0].table)
        require(bank.version == version and (bank.width, bank.height) == extent and len(bank.roots) == len(leaf.roots),
                "bank version, extent or root count differs from source")
        root_map = {r.root_signature_id:i for r,i in zip(leaf.roots, sorted(bank.roots), strict=True)}
        for slot, local in zip(slots, leaf.shaders, strict=True):
            row = model.shaders[slot-1]
            code = local.generated
            linked = lowered[5][slot-1]
            require(row.shader_id == slot and row.root_signature_id == root_map[local.root_signature_id] and
                    linked == replace(code, specialization_id=f"cue_{cues[0]:02d}.{code.specialization_id}"),
                    "wrong relocation or linked source program")
            result.append((bank.table, occurrences, local.shader_id, code, row))
    require(not banks, "foreign source-selected retained owner")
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
    account = _SAMPLED_ACCOUNT.get()
    if account is not None:
        path, peers = account
        # The local cap is the remaining shared allowance when this phase
        # actually starts; the controller also charges concurrent active time
        # continuously and retires all groups at aggregate exhaustion.
        remaining = min(remaining, check_sampled_usage(peers))
        require(remaining > 0, "three-profile verification budget exceeded")
        _record_sampling(path, start, None)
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
    end = time.monotonic()
    elapsed = end - start
    require(elapsed <= remaining, "three-profile verification budget exceeded")
    if account is not None:
        _record_sampling(path, start, end)
    require(metrics["distinct_compiles"] == len(cache) and metrics["matched_slots"] == len(records),
            "fresh compile or actual comparison count differs")
    return dict(extent=list(extent), source=film.digest, records=records, metrics=metrics, seconds=elapsed)
