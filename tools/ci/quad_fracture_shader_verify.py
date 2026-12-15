"""Bind the fracture recipe to independently compiled, actually scheduled Common roles."""
from types import SimpleNamespace

import film_quad_fracture as fracture
from film_role_demand import SharedCommonReplay, authored_cues, known_material_markers, require, resolve_scene_block, split_global_glare

ENTRIES = frozenset(("CSMain","FilmPrepare","FilmRefit"))


def source_demands(film, frame, shaders):
    import nw03_compiler as compiler
    import nw13_film

    selected = {}
    for ordinal, clip in enumerate(film.clips):
        child, errors = compiler.parse_graph_text(clip.graph, source_name=clip.target)
        require(child is not None and not errors,"invalid linked child for quad fracture replay")
        roots = compiler._reachable_shader_roots(child)
        if len(roots)!=1 or roots[0].operator_id!=nw13_film.OPERATOR:
            continue
        options = nw13_film.parse_production(roots[0].params["production"][0])
        if fracture.KEY in options:
            cue, = authored_cues(SimpleNamespace(clips=[clip],glare=getattr(film,"glare",None)))
            selected[ordinal] = cue
    demands = []
    actual_slots = set()
    radial_slots = set()
    if selected:
        starts = [i for i,op in enumerate(frame) if op.opcode=="frame.select_cue"]
        require(starts and starts[0]==0 and len(starts)==len(film.clips)+(film.credit is not None),
                "quad fracture source / scheduled cue count mismatch")
        for ordinal,cue in selected.items():
            first = starts[ordinal]
            limit = starts[ordinal+1] if ordinal+1<len(starts) else len(frame)
            body,_ = split_global_glare(ordinal,cue,frame[first:limit],shaders,known_markers=known_material_markers())
            rows,slots,_ = resolve_scene_block(ordinal,cue,body,shaders,
                                               known_markers=known_material_markers())
            require(not (slots&actual_slots) and {row.entry for row in rows}==ENTRIES,
                    "quad fracture requires exclusive sample, prepare and refit roles")
            feature = next(f for f in cue.features if f.name == fracture.KEY)
            if feature.version == fracture.RADIAL_VERSION:
                require(slots == {row.slot for row in rows},
                        "radial grid requires exactly the three scheduled scene roles")
                radial_slots.update(slots)
            actual_slots.update(slots)
            demands.extend(rows)
    markers = {i for i,shader in enumerate(shaders,1) if fracture.MARKER in shader.hlsl.splitlines()}
    require(markers==actual_slots and all(shaders[i-1].hlsl.count(fracture.MARKER)==1 for i in markers),
            "quad fracture markers disagree with authenticated source and scheduled roles")
    radial = {i for i, shader in enumerate(shaders, 1) if fracture.RADIAL_MARKER in shader.hlsl.splitlines()}
    require(radial == radial_slots and all(shaders[i-1].hlsl.count(fracture.RADIAL_MARKER) == 1 for i in radial),
            "radial marker differs from authored version and scheduled fracture slots")
    return demands


def verify_roles(shaders, actual, roles, replay):
    require(len(shaders)==len(actual),"quad fracture package shader inventory differs from source")
    programs, cache = [], {}
    distinct,reused = 0,0
    for slot, entry in roles:
        expected, compiled = shaders[slot-1],actual[slot-1]
        require(entry in ENTRIES and expected.entry_point==entry and expected.target=="cs_6_0"
                and expected.thread_group==(8,8,1) and fracture.MARKER in expected.hlsl.splitlines()
                and (compiled.shader_id,compiled.entry_point,compiled.target,compiled.family,
                     compiled.thread_group_x,compiled.thread_group_y,compiled.thread_group_z)==
                    (slot,entry,expected.target,expected.family,*expected.thread_group),
                f"quad fracture role {entry} differs from its independently lowered slot")
        key = expected.hlsl_sha256,entry
        cache.setdefault(key,len(cache))
        result,compiles,reused_slot = replay.verify(slot,expected,compiled)
        distinct += compiles
        reused += reused_slot
        programs.append(dict(slot=slot,entry=entry,hlsl_sha256=expected.hlsl_sha256,**result))
    metrics = replay.metrics(distinct,len(programs),reused,len(cache))
    return programs,metrics


def verify_programs(film, frame, shaders, model, extent, *, archive=None, expires=None, shared=None):
    from solid_surface_shader_verify import SolidSurfaceReplay

    demands = source_demands(film,frame,shaders)
    if not demands:
        return None
    require(model.capability.toolchain_dxc_version=="1.8.2407.7" and
            model.capability.toolchain_identity=="dxc:1.8.2407.7",
            "quad fracture release replay requires the pinned actual Windows DXC")
    roles = ((d.slot,d.entry) for d in demands)
    if shared is None:
        with SolidSurfaceReplay(archive=archive,expires=expires) as replay:
            programs,metrics = verify_roles(shaders,model.shaders,roles,SharedCommonReplay(replay))
    else:
        programs,metrics = verify_roles(shaders,model.shaders,roles,shared)
    for row,demand in zip(programs,demands,strict=True):
        authored = demand.authored
        feature = next(f for f in authored.features if f.name==fracture.KEY)
        row["binding"] = dict(cue=demand.cue,begin=authored.begin,end=authored.end,local_start=authored.local_start,
                              scene_resource=16+demand.cue,child_digest=authored.child_digest,root=authored.root,
                              recipe_sha256=feature.binding_digest)
    return dict(format="nodewerk.quad-fracture-program-replay",version=1,extent=list(extent),
                source_digest=film.digest,programs=programs,metrics=metrics)
