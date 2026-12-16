"""Replay point-shadow and finite-optics source-selected Common programs.

This consumes independently lowered source, never producer-supplied HLSL.
Each extent owns a fresh pinned replay cache. Repeated actual shader records
are checked separately even when their expected program is identical.
"""
from types import SimpleNamespace

import film_point_shadow_casters as casters
import film_camera_optics as optics
import film_finite_receivers as receiver
import film_unlit_uv as unlit
import film_ordered_planar as planar
import film_finite_patches as patches
from film_role_demand import SharedCommonReplay, authored_cues, known_material_markers, require, resolve_scene_block, split_global_glare


SELECTED_MARKERS = (casters.MARKER,casters.MARKER_V2,receiver.MARKER,optics.MARKER,optics.ZOOM_MARKER,
                    unlit.MARKER,planar.MARKER,patches.MARKER)


def source_demands(film, frame, shaders):
    import nw03_compiler as compiler
    import nw13_film

    selected = {}
    for ordinal, clip in enumerate(film.clips):
        child, errors = compiler.parse_graph_text(clip.graph, source_name=clip.target)
        require(child is not None and not errors, "invalid linked child for caster replay")
        roots = compiler._reachable_shader_roots(child)
        # A mixed retained/SDF composition keeps its ordinary independent
        # context checks. Only an actual authored film root can demand this
        # feature; raster peers do not acquire a film-role interpretation.
        if len(roots) != 1 or roots[0].operator_id != nw13_film.OPERATOR:
            continue
        settings = nw13_film.parse_production(roots[0].params["production"][0])
        if any(feature in settings for feature in nw13_film.COMMON_SOURCE_KEYS):
            cue, = authored_cues(SimpleNamespace(clips=[clip],glare=getattr(film,"glare",None)))
            selected[ordinal] = cue
    demands = []
    compositor = None
    if selected:
        starts = [i for i, op in enumerate(frame) if op.opcode == "frame.select_cue"]
        require(starts and starts[0] == 0 and len(starts) == len(film.clips) + (film.credit is not None),
                "caster source / scheduled cue count mismatch")
        used = set()
        for ordinal, cue in selected.items():
            first = starts[ordinal]
            end = starts[ordinal + 1] if ordinal + 1 < len(starts) else len(frame)
            body,_ = split_global_glare(ordinal,cue,frame[first:end],shaders,known_markers=known_material_markers())
            rows, slots, overlay = resolve_scene_block(ordinal, cue, body, shaders,
                                                       known_markers=known_material_markers())
            require(not used.intersection(slots) and (compositor is None or compositor == overlay),
                    "caster cues share a scene role or disagree on the compositor")
            require({row.entry for row in rows} == {"CSMain", "FilmPrepare", "FilmRefit"},
                    "unsupported caster scene role inventory")
            used.update(slots)
            demands.extend(rows)
            compositor = overlay
    for marker in SELECTED_MARKERS:
        expected = {row.slot for row in demands for feature in row.authored.features
                    if feature.marker==marker and row.entry in feature.marker_entries}
        marked = {i for i, shader in enumerate(shaders,1) if marker in shader.hlsl.splitlines()}
        require(marked == expected and all(shaders[i-1].hlsl.count(marker)==1 for i in marked),
                "Common source markers differ from the independently authored slots")
    return demands, compositor


def verify_programs(film, frame, shaders, model, extent, *, archive=None, expires=None, shared=None):
    """Check selected primaries and their unchanged preparation/composition roles."""
    from solid_surface_shader_verify import SolidSurfaceReplay

    demands, compositor = source_demands(film, frame, shaders)
    if not demands:
        return None
    require(model.capability.toolchain_dxc_version == "1.8.2407.7"
            and model.capability.toolchain_identity == "dxc:1.8.2407.7",
            "caster replay requires the pinned actual Windows DXC")
    require(len(model.shaders) == len(shaders), "caster shader inventory differs from source")
    if shared is not None:
        return _verify(film,shaders,model,extent,demands,compositor,shared)
    timing = {} if expires is None else {"expires": expires}
    with SolidSurfaceReplay(archive=archive, **timing) as replay:
        return _verify(film,shaders,model,extent,demands,compositor,SharedCommonReplay(replay))


def _verify(film,shaders,model,extent,demands,compositor,replay):
    records,cache = [],{}
    distinct,reused,primary_compiles = 0,0,0
    for demand in [*demands,None]:
        slot = compositor if demand is None else demand.slot
        expected,actual = shaders[slot-1],model.shaders[slot-1]
        entry = "FilmCompose" if demand is None else demand.entry
        require((actual.shader_id,actual.entry_point,actual.target,actual.family,
                 actual.thread_group_x,actual.thread_group_y,actual.thread_group_z)==
                (slot,entry,"cs_6_0",expected.family,*expected.thread_group)
                and expected.entry_point==entry and expected.target=="cs_6_0"
                and expected.thread_group==(8,8,1),"caster shader descriptor differs from source")
        key = (expected.hlsl_sha256,entry,expected.target,expected.family,expected.thread_group)
        ordinal = cache.setdefault(key,len(cache))
        matched,compiles,reused_slot = replay.verify(slot,expected,actual,compositor=demand is None)
        distinct += compiles
        reused += reused_slot
        if entry=="CSMain":
            primary_compiles += compiles
        binding = None
        if demand is not None:
            authored = demand.authored
            features = [f for f in authored.features if f.marker in SELECTED_MARKERS]
            binding = dict(cue=demand.cue,begin=authored.begin,end=authored.end,local_start=authored.local_start,
                scene_resource=16+demand.cue,child_digest=authored.child_digest,root=authored.root,
                policy_digest=next((f.binding_digest for f in features if f.name==casters.KEY),None))
            if any(f.marker!=casters.MARKER for f in features):
                binding["features"] = [[f.name,f.version,f.binding_digest] for f in features]
        records.append(dict(slot=slot,entry=entry,binding=binding,
                            hlsl_sha256=expected.hlsl_sha256,expected_program=ordinal,**matched))
    metrics = replay.metrics(distinct,len(records),reused,len(cache))
    return dict(format="nodewerk.point-shadow-program-replay", version=1, extent=list(extent),
                source_digest=film.digest, programs=records, metrics=metrics,
                primary_compiles=primary_compiles,
                primary_comparisons=sum(row["entry"] == "CSMain" for row in records))
