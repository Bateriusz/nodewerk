"""Source-selected raw RDL4 and retained composition programs in delivered films.

Both exact consumer versions use one existing retained replay owner/cache and
the same aggregate allowance. Every actual slot is checked on cache hits.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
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
            with Path(path).open("rb") as stream:
                raw=stream.read(257)
        except FileNotFoundError:
            continue
        require(len(raw)<=256,"oversize sampled budget receipt")
        row=json.loads(raw)
        require(type(row) is dict and set(row) == {"start", "end"} and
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
    """Stock replay: leave the pre-transport selection unchanged."""
    return _demands(document, film, model, lowered, extent)


def _demands(document, film, model, lowered, extent, *, typed_records=None):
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
    if typed_records is not None:
        _require_typed_inventory(model, lowered, typed_records, before=True)
    if not selected:
        if typed_records is not None:
            _require_typed_inventory(model, lowered, typed_records)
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
        # Select from the admitted source consumer, never the sealed package.
        if typed_records is not None and version == 12:
            from nw06_retained_v12_program import _lower_typed_for_neutral
            leaf = _lower_typed_for_neutral(doc, retained.read(doc), extent)
        else:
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
        if typed_records is not None and version == 12:
            typed_records.extend(_typed_rdl12_bank(model, leaf, bank, root_map, slots, occurrences))
    require(not banks, "foreign source-selected retained owner")
    if typed_records is not None:
        _require_typed_inventory(model, lowered, typed_records)
    return result


_RGT1_ENTRY = "RetainedV12ProceduralGeometryTableCS"
_RGT1_LEGACY_ENTRY = "RetainedV12ProceduralGeometryCS"


@dataclass(frozen=True)
class _TypedRdl12Demand:
    table: int
    occurrences: tuple
    ordinal: int
    recipe: int
    resource: int
    upload: int
    dispatch: int
    local_slot: int
    root: int
    table_sha256: str
    recipe_sha256: str
    root_sha256: str
    windows_dxil_sha256: str
    code: object
    shader: object


def _require_typed_inventory(model, lowered, records, *, before=False):
    from nw06_retained_composition_v12_layout import PROCEDURAL_TABLES_TYPE

    sealed = {row.shader_id for row in model.shaders if row.entry_point == _RGT1_ENTRY}
    expected = {i for i, code in enumerate(lowered[5], 1) if code.entry_point == _RGT1_ENTRY}
    actual_tables = {p.parameter_id for p in model.parameters if p.type == PROCEDURAL_TABLES_TYPE}
    source_tables = {p.parameter_id for p in lowered[1] if p.type == PROCEDURAL_TABLES_TYPE}
    require(sealed == expected and actual_tables == source_tables, "typed RDL12 source/actual inventory differs")
    if before:
        require(not any(code.entry_point == _RGT1_LEGACY_ENTRY for code in lowered[5]),
                "typed RDL12 verifier forbids a fresh literal producer")
        return
    require(len(records) == len(expected) == len(source_tables)
            and {r.shader.shader_id for r in records} == expected
            and {r.resource for r in records} == source_tables,
            "typed RDL12 selected owner/table/slot inventory differs")


def _typed_rdl12_bank(model, leaf, bank, root_map, slots, occurrences):
    """Join independently lowered leaf values to the genuine linked owner."""
    import nw06_retained_composition_v12_layout as layout
    import nwp_retained_v12 as wire

    local_params = {p.parameter_id: p for p in leaf.parameters}
    linked_params = {p.parameter_id: p for p in model.parameters}
    local_owner, = (p for p in leaf.parameters if p.type == layout.TYPE)
    local_shape = wire.read_header(local_owner.value)
    linked_shape = wire.read_header(linked_params[bank.table].value)
    ids = wire.bind(linked_shape, local_shape)
    resource_ids = ids["resource_ref"]
    require(resource_ids[local_owner.parameter_id] == bank.table, "typed RDL12 relocated owner differs")
    by_local = {local.shader_id: (slot, local) for slot, local in zip(slots, leaf.shaders, strict=True)}
    local_roots = {r.root_signature_id: r for r in leaf.roots}
    linked_roots = {r.root_signature_id: r for r in model.root_signatures}
    init = model.initialization

    def unique_index(opcode, operands):
        matches = [i for i, op in enumerate(init)
                   if op.opcode == opcode and tuple((a.type, a.value) for a in op.operands) == operands]
        require(len(matches) == 1, "typed RDL12 missing or repeated INIT role")
        return matches[0]

    for ordinal, geo in enumerate(local_shape.geometries):
        if geo[2] != layout.PROCEDURAL_TABLES:
            continue
        slot, local = by_local[601 + ordinal]
        row = model.shaders[slot - 1]
        recipe, data = linked_shape.geometries[ordinal][1], linked_shape.geometries[ordinal][11]
        require({recipe, data} <= bank.resources and slot in bank.shaders,
                "typed RDL12 resource or slot outside its bank")
        for original, relocated in ((geo[1], recipe), (geo[11], data)):
            template = local_params[original]
            value = wire.relocate_recipe(template, resource_ids, parameters=local_params)
            require(linked_params[relocated] == replace(template, parameter_id=relocated,
                    name=f"nw.buffer.init.{relocated}", value=value), "typed RDL12 relocated recipe/table differs")
        root = root_map[layout.PROCEDURAL_TABLES_ROOT]
        root_record = linked_roots[root]
        require(local.root_signature_id == layout.PROCEDURAL_TABLES_ROOT
                and row.root_signature_id == root and root in bank.roots
                and root_record == replace(local_roots[layout.PROCEDURAL_TABLES_ROOT], root_signature_id=root)
                and (root_record.bindings[5].name, root_record.bindings[5].usage,
                     root_record.bindings[5].slot, root_record.bindings[5].space,
                     root_record.bindings[5].root_parameter) == (layout.PROCEDURAL_TABLES_NAME,"srv",1,0,5),
                "typed RDL12 relocated root differs")
        create = unique_index("init.create_pipeline", (("shader_ref",slot),("root_signature_ref",root)))
        upload = unique_index("init.upload_resource", (("resource_ref",data),))
        groups = ((geo[4] + 63) // 64, 1, 1)
        dispatch = unique_index("init.dispatch", (*(("u32",n) for n in groups),("shader_ref",slot)))
        def role_at(index, opcode, operands):
            if index < 0:
                return False
            op = init[index]
            return op.opcode == opcode and tuple((a.type,a.value) for a in op.operands) == operands
        require(create < upload < dispatch - 7 and
                role_at(dispatch-7,"init.set_root_signature",(("root_signature_ref",root),)) and
                role_at(dispatch-2,"init.set_descriptor_table",(("u32",4),("string","cbv_srv_uav"),("resource_ref",recipe))) and
                role_at(dispatch-1,"init.set_descriptor_table",(("u32",5),("string","cbv_srv_uav"),("resource_ref",data))),
                "typed RDL12 INIT ordering or bindings differ")
        require(local.generated.entry_point == row.entry_point == _RGT1_ENTRY,
                "typed RDL12 expected shader entry differs")
        yield _TypedRdl12Demand(bank.table,tuple(map(tuple,occurrences)),ordinal,recipe,data,upload,dispatch,
                               local.shader_id,root,sha256(linked_params[data].value).hexdigest(),
                               sha256(linked_params[recipe].value).hexdigest(),sha256(root_record.blob).hexdigest(),
                               sha256(row.blob).hexdigest(),local.generated,row)


def _typed_rdl12_neutral_demands(document, film, model, lowered, extent):
    """Neutral-only current source policy. No legacy fallback or delivery authority."""
    typed_records = []
    selected = _demands(document, film, model, lowered, extent, typed_records=typed_records)
    return selected, tuple(typed_records)


def _compare_typed_rdl12_role(replay, demand):
    """An expected-code cache hit must still validate these exact actual bytes."""
    checked = compare_role(replay, demand.code, demand.shader)
    require(type(checked) is dict and
            checked.get("windows_dxil_sha256") == demand.windows_dxil_sha256 == sha256(demand.shader.blob).hexdigest(),
            "typed RDL12 replay did not bind the exact actual bytes")
    return checked


def verify_programs(document, film, model, lowered, extent, *, archive=None, remaining=900,
                    _typed_records_out=None, _absolute_expires=None):
    start = time.monotonic()
    if _absolute_expires is not None:
        remaining=min(remaining,_absolute_expires-start)
        require(remaining>0,"absolute linked replay expired before source projection")
    from solid_surface_shader_verify import SolidSurfaceReplay
    from raster_shader_verify import RasterShaderReplay

    typed = {}
    if _typed_records_out is None:
        selected = demands(document, film, model, lowered, extent)
    else:
        require(type(_typed_records_out) is list and not _typed_records_out,
                "typed delivery evidence output must be empty")
        selected, records = _typed_rdl12_neutral_demands(document, film, model, lowered, extent)
        typed = {row.shader.shader_id:row for row in records}
        require(len(typed)==len(records), "duplicate typed delivery slots")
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
    cache, records, typed_checked = {}, [], []
    replay_end=start+remaining
    if _absolute_expires is not None:
        replay_end=min(replay_end,_absolute_expires)
    with SolidSurfaceReplay(archive=archive, expires=replay_end) as tooling:
        replay = RasterShaderReplay(tooling)
        for table, occurrences, local_slot, code, row in selected:
            require(time.monotonic() - start < remaining, "three-profile verification budget exceeded")
            ordinal = cache.setdefault(expected_key(code), len(cache))
            claim = typed.get(row.shader_id)
            checked = compare_role(replay, code, row) if claim is None else _compare_typed_rdl12_role(replay, claim)
            if claim is not None:
                from retained_v12_delivery import project_record
                typed_checked.append(project_record(claim, checked))
            records.append(dict(slot=row.shader_id, local_slot=local_slot, root=row.root_signature_id,
                                entry=code.entry_point, family=code.family, target=code.target,
                                group=list(code.thread_group), table=table, occurrences=occurrences,
                                hlsl_sha256=code.hlsl_sha256, expected_program=ordinal, **checked))
        metrics = tooling.metrics()
    end = time.monotonic()
    elapsed = end - start
    require(elapsed<=remaining and (_absolute_expires is None or end<_absolute_expires),
            "three-profile verification budget exceeded")
    if account is not None:
        _record_sampling(path, start, end)
    require(metrics["distinct_compiles"] == len(cache) and metrics["matched_slots"] == len(records),
            "fresh compile or actual comparison count differs")
    if _typed_records_out is not None:
        require(len(typed_checked)==len(typed), "incomplete typed delivery slot comparisons")
        _typed_records_out.extend(typed_checked)
    return dict(extent=list(extent), source=film.digest, records=records, metrics=metrics, seconds=elapsed)
