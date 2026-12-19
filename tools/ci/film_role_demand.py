"""Bind authored film feature demands to independently lowered scheduled slots.

Never discover a feature from a sealed shader, its ordinal, or its filename.
The artifact verifier must first authenticate the source and verify the
embedded resources, commands and descriptors against independent lowering.
"""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json

from film_shader_roles import entry_name


@dataclass(frozen=True)
class Feature:
    name: str
    version: int
    binding_digest: str
    marker: str
    entries: tuple[str, ...]
    # Historical features are emitted in every scene-role translation unit.
    # A primary-only specialization must not leak into Prepare or Refit.
    marker_entries: tuple[str, ...] | None = None


@dataclass(frozen=True)
class CueDemand:
    begin: int
    end: int
    local_start: int
    child_digest: str
    root: str
    features: tuple[Feature, ...]
    glare: Feature | None = None


@dataclass(frozen=True)
class SlotDemand:
    cue: int
    authored: CueDemand
    entry: str
    slot: int


class SharedCommonReplay:
    """One exact-profile replay owner for overlapping source features."""

    def __init__(self, tool):
        self.tool = tool
        self.ordinals = {}
        self.matches = {}

    def verify(self, slot, expected, actual, *, compositor=False):
        key = (expected.hlsl_sha256,expected.entry_point,expected.target,expected.family,expected.thread_group)
        digest = sha256(actual.blob).hexdigest()
        if slot in self.matches:
            prior_key,prior_digest,proof = self.matches[slot]
            require((prior_key,prior_digest)==(key,digest),"shared Common role or compiled bytes changed")
            return proof,0,1
        before = self.tool.metrics()["distinct_compiles"]
        new_key = key not in self.ordinals
        ordinal = self.ordinals.setdefault(key,len(self.ordinals))
        arguments = dict(hlsl=expected.hlsl,slot=ordinal,actual_dxil=actual.blob)
        proof = (self.tool.verify_layered_compositor(**arguments) if compositor else
                 self.tool.verify(**arguments,entry_point=expected.entry_point))
        require(proof["windows_dxil_sha256"]==digest,"shared Common role tool receipt changed compiled bytes")
        compiles = self.tool.metrics()["distinct_compiles"]-before
        require(compiles==int(new_key),"shared Common role compile count differs")
        self.matches[slot] = key,digest,proof
        return proof,compiles,0

    def metrics(self, distinct, matches, reused, expected_compiles):
        result = dict(self.tool.metrics(),distinct_compiles=distinct,matched_slots=matches)
        if reused or distinct != expected_compiles:
            result.update(reused_slots=reused,reused_compile_keys=expected_compiles-distinct)
        return result


def _digest(value):
    return sha256(json.dumps(value,ensure_ascii=True,allow_nan=False,
                             sort_keys=True,separators=(",",":")).encode("ascii")).hexdigest()


def authored_cues(film):
    """Derive exact source demands before looking at lowering/compiled inputs."""
    import nw03_compiler as compiler
    import nw13_film
    import film_projected_surface as projected
    import film_projected_surface_hlsl as projected_hlsl
    import film_solid_surface as solid
    import film_screen_layers as screen
    import film_screen_layers_hlsl as screen_hlsl
    import film_point_shadow_casters as casters
    import film_convex_fields as convex
    import film_quad_fracture as fracture
    import film_camera_optics as optics
    import film_finite_receivers as receiver
    import film_source_point_lights as source_lights
    import film_ordered_ribbons as ribbons
    import film_unlit_uv as unlit
    import film_ordered_planar as planar
    import film_finite_patches as patches
    from film_glare_wire import STAGES as glare_stages

    cache={}
    glare=getattr(film,"glare",None)
    global_feature=Feature("glare",1,_digest(asdict(glare)),"",glare_stages) if glare else None
    for clip in film.clips:
        # Closure comes from the independently authenticated source archive and
        # exact linked graph reader; retain every occurrence, even if identical.
        identity=_digest(clip.sources)
        if identity not in cache:
            child,errors=compiler.parse_graph_text(clip.graph,source_name=clip.target)
            require(child is not None and not errors,"invalid authored linked child")
            roots=compiler._reachable_shader_roots(child)
            require(len(roots)==1 and roots[0].operator_id==nw13_film.OPERATOR,
                    "expected one reachable film root")
            root=roots[0]
            options=nw13_film.parse_production(root.params["production"][0])
            require(not (solid.KEY in options and projected.KEY in options),"mixed projected and v1 clip")
            features=[]
            if solid.KEY in options:
                binding=options[solid.KEY]
                rows=binding["materials"]
                active=any("color" in row or ("bump" in row and row["bump"]["height"]!=0)
                           for row in rows.values())
                if binding["version"] in (2,3,4):
                    scene=json.loads(root.params["scene"][0])
                    ids=tuple(m["id"] for m in scene["materials"])
                    used={obj["material"] for obj in scene["objects"]}
                    post=solid.postlight_bindings(binding,ids,used)
                    canonical=[
                        (slot,name,tuple(o["id"] for o in scene["objects"] if o["material"]==name),asdict(post[name]))
                        for slot,name in enumerate(ids) if name in post]
                    if binding["version"] == 4:
                        profiles = solid.relief_bindings(binding, post)
                        canonical = [(*row, asdict(profiles[row[1]]) if row[1] in profiles else None)
                                     for row in canonical]
                    marker={2: solid.POSTLIGHT_MARKER, 3: solid.ROUNDED_RECT_MARKER,
                            4: solid.relief.MARKER}[binding["version"]]
                    features.append(Feature(solid.KEY,binding["version"],_digest((binding,canonical)),marker,
                                            ("CSMain","FilmPrepare","FilmRefit")))
                elif active:
                    features.append(Feature(solid.KEY,1,_digest(binding),solid.MARKER,("CSMain",)))
            if projected.KEY in options:
                scene=json.loads(root.params["scene"][0])
                used={obj["material"] for obj in scene["objects"]}
                layers=projected.parse(options[projected.KEY],scene["duration_ticks"],
                                       tuple(m["id"] for m in scene["materials"] if m["id"] in used))
                canonical={name:[asdict(layer) for layer in rows] for name,rows in layers.items()}
                features.append(Feature(projected.KEY,1,_digest(canonical),projected_hlsl.MARKER,
                                        ("CSMain","FilmPrepare","FilmRefit")))
            if screen.KEY in options:
                binding=options[screen.KEY]
                scene=json.loads(root.params["scene"][0])
                # Validate the authored binding against child duration before
                # using its identity; never select a role by a binary marker.
                screen.parse(binding,scene["duration_ticks"])
                features.append(Feature(screen.KEY,binding["version"],_digest(binding),screen_hlsl.MARKER,("CSMain",)))
            if casters.KEY in options:
                binding=options[casters.KEY]
                if binding["version"]==1:
                    scene=json.loads(root.params["scene"][0])
                    policy=casters.parse(binding,tuple(obj["id"] for obj in scene["objects"]))
                    canonical=(policy.ids,tuple(sorted(policy.ordinals)),policy.ranges)
                    marker=casters.MARKER
                else:
                    # The verified independent lowering resolves generated rank
                    # names together with the original authored object names.
                    require(binding["version"]==2,"unsupported authored point-shadow policy version")
                    canonical=binding
                    marker=casters.MARKER_V2
                features.append(Feature(casters.KEY,binding["version"],_digest(canonical),marker,
                                        ("CSMain","FilmPrepare","FilmRefit"),("CSMain",)))
            if receiver.KEY in options:
                binding=options[receiver.KEY]
                features.append(Feature(receiver.KEY,1,_digest(binding),receiver.MARKER,
                                        ("CSMain",),("CSMain",)))
            if optics.KEY in options:
                binding=options[optics.KEY]
                version=binding.get("version")
                require(type(version) is int and version in (1,2,3),"unsupported authored optics version")
                marker = optics.ZOOM_MARKER if version == 3 else optics.MARKER
                features.append(Feature(optics.KEY,version,_digest(binding),marker,
                                        ("CSMain","FilmPrepare","FilmRefit"),("CSMain","FilmPrepare")))
            if source_lights.KEY in options:
                binding=options[source_lights.KEY]
                require(type(binding.get("version")) is int and binding["version"]==1,
                        "unsupported source point light version")
                features.append(Feature(source_lights.KEY,1,_digest(binding),source_lights.MARKER,
                                        ("CSMain","FilmPrepare","FilmRefit"),("CSMain","FilmPrepare")))
            if ribbons.KEY in options:
                binding=options[ribbons.KEY]
                require(type(binding.get("version")) is int and binding["version"]==1,
                        "unsupported authored ordered ribbon version")
                features.append(Feature(ribbons.KEY,1,_digest(binding),ribbons.MARKER,
                                        ("CSMain","FilmPrepare","FilmRefit"),("CSMain","FilmPrepare")))
            for module in (unlit,planar,patches):
                if module.KEY in options:
                    binding=options[module.KEY]
                    require(type(binding.get("version")) is int and binding["version"]==1,
                            f"unsupported authored {module.KEY} version")
                    features.append(Feature(module.KEY,1,_digest(binding),module.MARKER,
                                            ("CSMain","FilmPrepare","FilmRefit"),("CSMain",)))
            if convex.KEY in options:
                # Selection is derived from the authenticated graph, never a
                # shader marker. The child digest also binds all stock node
                # parameters; ordinary independent lowering reconstructs the
                # canonical planes and caller before exact shader replay.
                _,recipes=nw13_film.graph_geometry(child,root)
                scene=json.loads(root.params["scene"][0])
                canonical=convex.parse(options[convex.KEY],recipes,
                                       {obj["geometry"] for obj in scene["objects"]})
                features.append(Feature(convex.KEY,1,_digest(canonical),convex.MARKER,
                                        ("CSMain","FilmPrepare","FilmRefit")))
            if fracture.KEY in options:
                binding=options[fracture.KEY]
                version=binding.get("version")
                require(type(version) is int and version in (fracture.VERSION,fracture.SOURCE_VERSION,
                                                               fracture.RADIAL_VERSION),
                        "unsupported authored quad fracture version")
                features.append(Feature(fracture.KEY,version,_digest(binding),fracture.MARKER,
                                        ("CSMain","FilmPrepare","FilmRefit")))
            cache[identity]=root.node_id,tuple(features)
        root,features=cache[identity]
        active_glare=global_feature if glare is not None and glare.active_in(clip.start,clip.end) else None
        yield CueDemand(clip.start,clip.end,clip.local_start,identity,root,features,active_glare)


def known_material_markers():
    from film_solid_surface import MARKER as SOLID, POSTLIGHT_MARKER as POSTLIGHT, ROUNDED_RECT_MARKER as ROUNDED
    from film_projected_surface_hlsl import MARKER as PROJECTED
    from film_screen_layers_hlsl import MARKER as SCREEN
    from film_point_shadow_casters import MARKER as CASTERS, MARKER_V2 as CASTERS_V2
    from film_convex_fields import MARKER as CONVEX
    from film_solid_relief import MARKER as RELIEF
    from film_quad_fracture import MARKER as FRACTURE
    from film_finite_receivers import MARKER as RECEIVER
    from film_camera_optics import MARKER as OPTICS, ZOOM_MARKER
    from film_source_point_lights import MARKER as SOURCE_LIGHTS
    from film_ordered_ribbons import MARKER as RIBBONS
    from film_unlit_uv import MARKER as UNLIT
    from film_ordered_planar import MARKER as PLANAR
    from film_finite_patches import MARKER as PATCHES
    return frozenset((SOLID,POSTLIGHT,ROUNDED,RELIEF,PROJECTED,SCREEN,CASTERS,CASTERS_V2,CONVEX,FRACTURE,
                      RECEIVER,OPTICS,ZOOM_MARKER,SOURCE_LIGHTS,RIBBONS,UNLIT,PLANAR,PATCHES))


def require(condition,reason):
    if not condition:
        raise ValueError(f"source-selected film replay: {reason}")


def _values(instruction,types):
    require(tuple(o.type for o in instruction.operands)==types,
            f"unexpected operands for {instruction.opcode}")
    return tuple(o.value for o in instruction.operands)


def resolve_scene_block(i, cue, block, shaders, *, known_markers):
    import film_camera_optics as optics

    """Resolve one ordinary scene occurrence from its source and actual schedule."""
    require(_values(block[0],("u32","u32","u32"))==(cue.begin,cue.end,cue.local_start),
            f"cue {i} has wrong source time range")
    overlay=None
    used=set()
    demands=[]
    active={f.marker:f for f in cue.features}
    require(len(active)==len(cue.features) and set(active)<=set(known_markers),
            f"cue {i} has an unknown or duplicate source feature")
    wanted={role for feature in cue.features for role in feature.entries}
    for role in wanted:
        entry_name(role)
    roles=[]
    source_bound=0
    for ins in block:
        if ins.opcode=="frame.set_descriptor_table":
            bind,kind,resource=_values(ins,("u32","string","resource_ref"))
            if bind==2 and resource!=8:  # NWP whole-film scene descriptor, not compositor atlas.
                require(kind=="cbv_srv_uav" and resource==16+i,
                        f"cue {i} has wrong scene resource")
                source_bound+=1
            continue
        if ins.opcode!="frame.dispatch":
            continue
        _,_,_,slot=_values(ins,("u32","u32","u32","shader_ref"))
        require(type(slot) is int and 1<=slot<=len(shaders),
                f"cue {i} dispatch references an absent slot")
        sh=shaders[slot-1]
        role=sh.entry_point
        roles.append(role)
        lines=sh.hlsl.splitlines()
        present={mark for mark in known_markers if mark in lines}
        require(all(lines.count(mark)==1 for mark in present),
                f"cue {i} role {role} has a repeated feature marker")
        if role=="FilmCompose":
            require(not present and (overlay is None or overlay==slot),
                    "unexpected compositor program")
            overlay=slot
            continue
        require(source_bound==1 and slot not in used,
                f"cue {i} has a missing scene binding or repeated shader slot")
        used.add(slot)
        markers={mark for mark,feature in active.items()
                 if feature.marker_entries is None or role in feature.marker_entries}
        require(present==markers,f"cue {i} role {role} has wrong feature markers")
        if role in wanted:
            require(sh.target=="cs_6_0" and sh.thread_group==(8,8,1),
                    f"cue {i} role {role} has wrong target or thread group")
            demands.append(SlotDemand(i,cue,role,slot))
    require(source_bound==1 and roles[:3]==["FilmPrepare","FilmRefit","CSMain"] and
            roles[-1]=="FilmCompose" and len(set(roles))==len(roles) and wanted<=set(roles),
            f"cue {i} has a missing, repeated or reordered scheduled role")
    if optics.ZOOM_MARKER in active:
        # Only the paired prepare and primary understand the private slope
        # lane. Reconstruct the common UAV binding and barriers for this cue.
        from nwp_package import prepared_scene_commands

        require(len(roles)==4, f"cue {i} has an extra zoom camera consumer")
        prepare, refit, primary, _ = [j for j, op in enumerate(block) if op.opcode=="frame.dispatch"]
        shape = ("u32","u32","u32","shader_ref")
        *groups, writer = _values(block[prepare], shape)
        *refit_groups, _ = _values(block[refit], shape)
        reader = _values(block[primary], shape)[3]
        expected = prepared_scene_commands(groups, writer, refit_groups=refit_groups)
        require(reader+1==writer and prepare>=2 and tuple(block[prepare-2:primary])==expected,
                f"cue {i} has a broken prepared zoom binding")
        for slot in (writer, reader):
            shader = shaders[slot-1]
            optics.require_zoom_role(shader.hlsl, shader.entry_point)
    return demands,used,overlay


def split_global_glare(i, cue, block, shaders, *, known_markers):
    """Receive the source-owned post suffix before inspecting scene-only roles."""
    if cue.glare is None:
        return block,()
    from film_glare_wire import FRAME_COMMANDS, PREFIX_COMMANDS, RESOURCE, WORK_WIDTH, WORK_HEIGHT

    stop=len(block)-4
    start=stop-FRAME_COMMANDS
    require(start>0 and block[start].opcode=="frame.global_clock"
            and _values(block[start],())==()
            and block[start+4].opcode=="frame.set_descriptor_table"
            and _values(block[start+4],("u32","string","resource_ref"))==(2,"cbv_srv_uav",RESOURCE),
            f"cue {i} has no global Glare recipe binding")
    full=_values(block[-2],("u32","u32","u32","shader_ref"))[:3]
    current=[]
    for index,entry in enumerate(cue.glare.entries):
        dispatch=block[start+PREFIX_COMMANDS+2*index]
        groups=full if index in (0,len(cue.glare.entries)-1) else (WORK_WIDTH//8,WORK_HEIGHT//8,1)
        x,y,z,slot=_values(dispatch,("u32","u32","u32","shader_ref"))
        require(dispatch.opcode=="frame.dispatch" and (x,y,z)==groups and type(slot) is int and
                1<=slot<=len(shaders) and shaders[slot-1].entry_point==entry,
                f"cue {i} has the wrong global Glare stage {entry}")
        require(shaders[slot-1].target=="cs_6_0" and shaders[slot-1].thread_group==(8,8,1)
                and not set(shaders[slot-1].hlsl.splitlines()).intersection(known_markers),
                f"cue {i} global Glare role crosses the selected Common scene contract")
        current.append(slot)
    require(len(set(current))==len(current),"global Glare stages must have distinct slots")
    return (*block[:start],*block[stop:]),tuple(current)


def resolve(frame, shaders, cues, *, known_markers):
    """Match each source-cue occurrence, including repeated identical children.

    Uses the standard no-coda release-sample schedule, not a generic NWP
    entry-point registry. The fixed generic compositor is not a feature role.
    """
    starts=[i for i,op in enumerate(frame) if op.opcode=="frame.select_cue"]
    require(starts and starts[0]==0 and len(starts)==len(cues),
            "source / scheduled cue count mismatch")
    overlay=None
    used=set()
    demands=[]
    glare_slots=()
    for i,cue in enumerate(cues):
        offset,finish=starts[i],starts[i+1] if i+1<len(starts) else len(frame)
        block=frame[offset:finish]
        block,selected_slots=split_global_glare(i,cue,block,shaders,known_markers=known_markers)
        if selected_slots:
            require(not glare_slots or selected_slots==glare_slots,
                    "global Glare stages must reuse the same distinct slots")
            if not glare_slots:
                demands.extend(SlotDemand(i,cue,entry,slot) for entry,slot in zip(cue.glare.entries,selected_slots,strict=True))
                glare_slots=selected_slots
        selected,slots,compositor=resolve_scene_block(i,cue,block,shaders,known_markers=known_markers)
        require(not used.intersection(slots),f"cue {i} repeats another scene shader slot")
        require(overlay is None or overlay==compositor,"unexpected compositor program")
        overlay=compositor
        used.update(slots)
        demands.extend(selected)
    require(overlay is not None and overlay not in used and overlay not in glare_slots
            and not used.intersection(glare_slots) and len(used)+len(glare_slots)+1==len(shaders),
            "unassigned or overlapping shader slots")
    return demands
