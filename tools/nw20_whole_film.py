"""One native film package from the ordinary editable composition graph.

Clip inputs are lowered to immutable scene data and shader/program fragments
inside one package transaction. No clip is built as a production, exported as
an NWP, or linked as an executable. All entries share one display buffer,
timeline, title pass and procedural score. Raster leaves retain their own
typed initialization and stage roots; SDF entries share prepared scratch.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import time

import film_glare_wire as glare_wire
import film_scene_table
import film_surface_screen
import nw03_compiler as compiler
import nw13_film
from nw21_partition import PARTITION_CLIPS, PHYSICAL_STACK, near_first_source, stack_tail_source
import nwp_package as nwp

ROOT=Path(__file__).resolve().parents[1]
GLARE_SHADER = ROOT / "shaders/nw13/film_linked_glare.hlsl"
FAMILY=compiler.PASS_FAMILY
WIDTH,HEIGHT=1920,1080
RENDER_PROFILES={"1080p":(WIDTH,HEIGHT),"1440p":(2560,1440),"2160p":(3840,2160)}
OBSERVER_EXTENT=(160,90)
OUTPUT,PREPARED,ATLAS=2,7,8
BINDINGS=(
    nwp.RootBinding("params","cbv",0,0,0),
    nwp.RootBinding("output","uav",0,0,1),
    nwp.RootBinding("input","srv",0,0,2),
    nwp.RootBinding("film_prepared","uav",1,0,3),
)
ATLAS_HEADER=struct.Struct("<7I")
ATLAS_TITLE=struct.Struct("<7I2fI")
ATLAS_MAGIC=0x31414643
# Original Nodewerk credit is not a licensed reference title image. Keep the
# authored text editable and rasterize with a small deterministic builtin face.
# Rows are five bits, encoded as integers; lowercase forms are distinct.
GLYPHS={
 " ": (0,0,0,0,0,0,0), "A": (14,17,17,31,17,17,17), "B": (30,17,17,30,17,17,30),
 "C": (15,16,16,16,16,16,15), "D": (30,17,17,17,17,17,30), "E": (31,16,16,30,16,16,31),
 "F": (31,16,16,30,16,16,16), "G": (15,16,16,19,17,17,15), "H": (17,17,17,31,17,17,17),
 "I": (14,4,4,4,4,4,14), "J": (7,2,2,2,18,18,12), "K": (17,18,20,24,20,18,17),
 "L": (16,16,16,16,16,16,31), "M": (17,27,21,21,17,17,17), "N": (17,25,21,19,17,17,17),
 "O": (14,17,17,17,17,17,14), "P": (30,17,17,30,16,16,16), "Q": (14,17,17,17,21,18,13),
 "R": (30,17,17,30,20,18,17), "S": (15,16,16,14,1,1,30), "T": (31,4,4,4,4,4,4),
 "U": (17,17,17,17,17,17,14), "V": (17,17,17,17,17,10,4), "W": (17,17,17,21,21,21,10),
 "X": (17,17,10,4,10,17,17), "Y": (17,17,10,4,4,4,4), "Z": (31,1,2,4,8,16,31),
 "a": (0,0,14,1,15,17,15), "b": (16,16,30,17,17,17,30), "c": (0,0,15,16,16,16,15),
 "d": (1,1,15,17,17,17,15), "e": (0,0,14,17,31,16,15), "f": (3,4,4,14,4,4,4),
 "g": (0,15,17,17,15,1,14), "h": (16,16,30,17,17,17,17), "i": (4,0,12,4,4,4,14),
 "j": (2,0,6,2,2,18,12), "k": (16,16,18,20,24,20,18), "l": (12,4,4,4,4,4,14),
 "m": (0,0,26,21,21,21,21), "n": (0,0,30,17,17,17,17), "o": (0,0,14,17,17,17,14),
 "p": (0,30,17,17,30,16,16), "q": (0,15,17,17,15,1,1), "r": (0,0,22,25,16,16,16),
 "s": (0,0,15,16,14,1,30), "t": (4,4,14,4,4,4,3), "u": (0,0,17,17,17,19,13),
 "v": (0,0,17,17,17,10,4), "w": (0,0,17,17,21,21,10), "x": (0,0,17,10,4,10,17),
 "y": (0,17,17,17,15,1,14), "z": (0,0,31,2,4,8,31),
 "0": (14,17,19,21,25,17,14), "1": (4,12,4,4,4,4,14), "2": (14,17,1,2,4,8,31),
 "3": (30,1,1,14,1,1,30), "4": (2,6,10,18,31,2,2), "5": (31,16,16,30,1,1,30),
 "6": (14,16,16,30,17,17,14), "7": (31,1,2,4,8,8,8), "8": (14,17,17,14,17,17,14),
 "9": (14,17,17,15,1,1,14), ".": (0,0,0,0,0,12,12), "-": (0,0,0,14,0,0,0),
 ":": (0,12,12,0,12,12,0), "!": (4,4,4,4,4,0,4),
}


def reference_delivery(document):
    """Preserve the historical directory ABI only for the in-tree reference project.

    Never select a compatibility profile by user-assigned clip label or output name.
    An external graph named the_cube.nwgraph is still an independent production.
    """
    from nw20_composition import GRAPH
    return Path(document.source_name).resolve() == (ROOT / GRAPH).resolve()


def wide_literal(text):
    units = text.encode("utf-16-le")
    return "L\"" + "".join(f"\\x{int.from_bytes(units[i:i+2], 'little'):04x}"
                           for i in range(0, len(units), 2)) + "\""


def require(condition,message):
    if not condition:
        raise ValueError(message)


def _require_observer(film, extent):
    require(extent==OBSERVER_EXTENT==(film.width,film.height) and len(film.clips)==1
            and not film.titles and film.credit is None
            and film.clips[0].start==film.clips[0].local_start==0
            and film.clips[0].end==film.end==film.score_end,
            "expected one untitled 160x90 observer cue starting at zero")


def credit_mask(text):
    require(bool(text.strip()) and all(letter in GLYPHS for letter in text),
            "the centered coda font supports letters, digits, spaces, and .-:!")
    cells=6*len(text)-1
    scale=min(6,WIDTH//cells)
    require(scale>=1,"coda text exceeds the Full-HD canvas")
    width=cells*scale
    height=7*scale
    mask=bytearray(width*height)
    for col,letter in enumerate(text):
        for row,bits in enumerate(GLYPHS[letter]):
            for x in range(5):
                if not bits & (1<<(4-x)): continue
                start=(col*6+x)*scale
                for y in range(row*scale,(row+1)*scale):
                    mask[y*width+start:y*width+start+scale]=b"\xff"*scale
    return ((WIDTH-width)//2,(HEIGHT-height)//2,width,height),bytes(mask)


def overlay_atlas(film, render_extent=(WIDTH,HEIGHT), *, observer=False):
    from nw20_composition import title_output_pixels

    if observer:
        _require_observer(film,render_extent)
    else:
        require(render_extent in RENDER_PROFILES.values(),"unsupported whole-film output raster")
    rows=[(t.start,t.end,t.fade_in,t.fade_out,*title_output_pixels(t,render_extent)) for t in film.titles]
    if film.credit is not None:
        require(render_extent==(WIDTH,HEIGHT),"expanded whole-film output requires the source outro, not a legacy coda")
        rows.append((film.score_end,film.end,0.,1.,*credit_mask(film.credit)))
    require(ATLAS_HEADER.size + ATLAS_TITLE.size * len(rows) <= nwp.MAX_BLOB_BYTES,
            "composition title metadata exceeds the package format")
    header=ATLAS_HEADER.pack(ATLAS_MAGIC,len(film.titles),film.score_end,film.end,
                             len(film.titles),*render_extent)
    base=(len(header)+len(rows)*ATLAS_TITLE.size)//4
    # Keep every existing fitting atlas byte-identical. Large native profiles
    # may reuse an earlier identical mask without changing the title rows or
    # their independent timing, position and compositing operations.
    unshared=base*4+sum((len(row[-1])+3)&~3 for row in rows)
    share=(render_extent in (RENDER_PROFILES["1440p"], RENDER_PROFILES["2160p"])
           and film.credit is None and unshared>nwp.MAX_BLOB_BYTES)
    allocated={}
    meta,bytes_ = [],bytearray()
    for start,end,fade_in,fade_out,rect,mask in rows:
        key=(rect[2],rect[3],bytes(mask)) if share else None
        word=allocated.get(key) if share else None
        if word is None:
            word=base+len(bytes_)//4
            bytes_.extend(mask)
            bytes_.extend(bytes((-len(mask))%4))
            if share:
                allocated[key]=word
        meta.append(ATLAS_TITLE.pack(start,end,*rect,word,
                                     fade_in,fade_out,0))
    payload=header+b"".join(meta)+bytes_
    require(len(payload)<=nwp.MAX_BLOB_BYTES,"composition title atlas exceeds the existing package bound")
    return payload


def ins(op,*operands):
    return nwp.Instruction(op,tuple(nwp.InstructionOperand(k,v) for k,v in operands))


def root():
    return ins("frame.set_root_signature",("root_signature_ref",1))


def constants():
    return ins("frame.set_root_constants",("u32",0),("resource_ref",1),("u32",4))


def table(slot,resource):
    return ins("frame.set_descriptor_table",("u32",slot),("string","cbv_srv_uav"),("resource_ref",resource))


def barrier(resource):
    return ins("frame.barrier",("u32",4),("resource_ref",resource))


def dispatch(groups,shader_id):
    return ins("frame.dispatch",*(("u32",v) for v in groups),("shader_ref",shader_id))


def select(begin,end,local):
    return ins("frame.select_cue",("u32",begin),("u32",end),("u32",local))


def gpu_buffer(id_,name,format_,usage,size,slot=0):
    return nwp.ResourceDescriptor(resource_id=id_,name=name,kind="buffer",
            format=format_,usage=usage,pass_family=FAMILY,binding_slot=slot,binding_space=0,
            size_bytes=size)


def param(id_,name,type_,data,phase="initialization"):
    return nwp.ParameterRecord(id_,name,type_,phase,len(data)//4,data)


def scene_program(clip,ordinal,scene_resource,first_shader,render_extent=(WIDTH,HEIGHT),*,
                  near_first=True,height_cache=True,pre_height_cache=True,partition_stack=False,portable_scene=False,
                  observer=False):
    return _scene_program(clip,ordinal,scene_resource,first_shader,render_extent,
          near_first=near_first,height_cache=height_cache,pre_height_cache=pre_height_cache,
          partition_stack=partition_stack,portable_scene=portable_scene,observer=observer)


def _scene_program(clip,ordinal,scene_resource,first_shader,render_extent,*,
                  near_first,height_cache,pre_height_cache,partition_stack,portable_scene,
                  observer=False,_catalog=None):
    from nw20_composition import _refuse_fx9_linked, _refuse_fx9_materialized

    source = clip.graph
    _refuse_fx9_linked(source)
    # Graph edges selected the admitted source below. Its specialized shader
    # entries are components of this frame program, never export targets.
    if _catalog is None:
        child,issues=compiler.parse_graph_text(source,source_name=clip.target)
        require(child is not None and not issues,f"unusable linked clip: {clip.label}")
    else:
        peer, admitted = _catalog
        child = peer.graph
        require(source is child.source_text and clip.target==peer.name,
                "CAT source film custody changed")
    _refuse_fx9_materialized(child)
    shader_roots=compiler._reachable_shader_roots(child)
    require(len(shader_roots)==1 and shader_roots[0].operator_id==nw13_film.OPERATOR
            and nw13_film.history.read_feedback(child) is None,
            f"composition requires an ordinary stateless film input: {clip.label}")
    film_root=shader_roots[0]
    profile_extent=None if observer or render_extent==(WIDTH,HEIGHT) else render_extent
    film,extent,_=(nw13_film.admit_film(child,film_root,composition_extent=profile_extent,portable_scene=portable_scene)
                   if _catalog is None else admitted)
    _,recipes,bounds,scene,settings,particles=film
    require(extent.extent==render_extent and extent.profile=="production-v1",
            f"composition clip has unsupported output: {clip.label}")
    require(particles is None,f"composition does not admit particle-history clips: {clip.label}")
    if _catalog is None:
        generated,issues=compiler.lower_to_fused_hlsl(child,composition_extent=profile_extent,
                                               portable_scene=portable_scene,point_shadow_primary=False)
    else:
        generated=[compiler._lower_film_shader(child,film_root,compiler.ENTRY_POINT,compiler.SHADER_TARGET,
            None,None,None,None,portable_scene=True,point_shadow_primary=False,_catalog_admitted=admitted)]
        issues=[]
    if len(generated)!=1 or issues:
        raise compiler.CompilerError(f"whole-film clip {clip.label} requires one stateless native raster",issues)
    main=generated[0]
    names=["CSMain","FilmPrepare","FilmRefit"]
    data=nw13_film.packed_scene(scene,recipes,bounds,settings["rendering"]["epsilon"],portable_scene=portable_scene)
    scratch,groups=film_scene_table.prepared_layout_from_blob(data,False)
    surface=scene.film_surfaces
    if surface and surface["screen"]:
        screen=surface["screen"]
        names.extend(film_surface_screen.ordered_entries(screen["order"]))
        scratch+=film_surface_screen.scratch_bytes(*render_extent,bool(screen["depth_of_field"]))
    shaders=[replace(main,entry_point=name,specialization_id=f"cue_{ordinal:02d}.{name}")
             for name in names]
    if (scene.film_point_shadow_casters is not None or scene.film_finite_receivers
            or scene.film_camera_optics or scene.film_source_point_lights or scene.film_ordered_ribbons
            or scene.film_unlit_uv or scene.film_ordered_planar or scene.film_finite_patches):
        shaders=[replace(shader,hlsl=nw13_film.specialize_common_role(
            shader.hlsl,scene,shader.entry_point,render_extent)) for shader in shaders]
    # A clip label is editable independently of its linked production.
    if (near_first and render_extent==RENDER_PROFILES["2160p"] and clip.label in PARTITION_CLIPS
            and surface is not None and surface["partition"] is not None):
        # Keep identical source for every non-primary entry, including
        # preparation, AO, compositing, and all other resolution profiles.
        primary=replace(shaders[0],hlsl=near_first_source(shaders[0].hlsl))
        if partition_stack and PHYSICAL_STACK.get(clip.label)==(
                ordinal,scene_resource,first_shader,primary.hlsl_sha256,sha256(data).hexdigest()):
            primary=replace(primary,hlsl=stack_tail_source(primary.hlsl))
        shaders[0]=primary
    if height_cache and render_extent==RENDER_PROFILES["2160p"] and (ordinal,scene_resource,first_shader)==(8,24,127):
        # Import only at the native whole-film lowering point: the probe/proof
        # module can still reconstruct the pre-promotion cue without recursion.
        from nw21_break_cache import canonical_cue, candidate_hlsl
        if canonical_cue(clip):
            require(names[:4]==["CSMain","FilmPrepare","FilmRefit","FilmSurfaceAO"] and tuple(groups)==(1,1,1),
                    "c_break height-cache dispatch or scratch lifetime changed")
            for i in (0,1):
                shaders[i]=replace(shaders[i],hlsl=candidate_hlsl(shaders[i].hlsl))
    frame=[select(clip.start,clip.end,clip.local_start),ins("frame.set_timeline",("u32",1),("u64",0)),
           root(),constants(),table(1,OUTPUT),table(2,scene_resource)]
    frame.extend(nwp.prepared_scene_commands(groups,first_shader+1,
                 refit_groups=film_scene_table.refit_groups_from_blob(data,False)))
    frame.append(dispatch(extent.groups,first_shader))
    for i,name in enumerate(names[3:],first_shader+3):
        frame.extend((barrier(OUTPUT),barrier(PREPARED),
                      dispatch(film_surface_screen.entry_groups(name,*render_extent),i)))
    if pre_height_cache and render_extent==RENDER_PROFILES["2160p"] and ordinal in (4,7):
        # Promote only the four physically qualified DXIL slots. Other
        # edited compositions retain their ordinary per-ray evaluation.
        from nw21_pre_height_probe import admitted_cue, candidate, check_local_schedule
        cue=admitted_cue(clip,ordinal,scene_resource,first_shader)
        if cue is not None:
            check_local_schedule(cue,data,scratch,frame)
            for i in (0,1):
                shaders[i]=replace(shaders[i],hlsl=candidate(shaders[i].hlsl,cue))
    return data,scratch,shaders,frame


def overlay_shader(render_extent=(WIDTH,HEIGHT), *, observer=False):
    require(render_extent==OBSERVER_EXTENT if observer else render_extent in RENDER_PROFILES.values(),
            "unsupported title-compositor raster")
    source=(ROOT/"shaders/nw13/film_composition.hlsl").read_text(encoding="utf-8")
    if render_extent!=(WIDTH,HEIGHT):
        # The legacy source (and therefore the Full HD fingerprint) stays
        # byte-identical. All three native shape checks must move together:
        # dispatch clipping, row addressing and exact CFA1 atlas admission.
        width,height=render_extent
        for anchor,value in (
            ("id.x>=1920u || id.y>=1080u",f"id.x>={width}u || id.y>={height}u"),
            ("id.y*1920u+id.x",f"id.y*{width}u+id.x"),
            ("titleAtlas[5]!=1920u || titleAtlas[6]!=1080u",
             f"titleAtlas[5]!={width}u || titleAtlas[6]!={height}u"),
        ):
            require(source.count(anchor)==1,"title-compositor native shape anchor changed")
            source=source.replace(anchor,value)
    return compiler.GeneratedShader(specialization_id="film-composition", entry_point="FilmCompose",
                target="cs_6_0",family=FAMILY,hlsl=source,
                source_map=(),root_expression="whole-film overlay",root_node_ids=(),thread_group=(8,8,1))



def _catalog_empty_compositor(film, extent, meter):
    """Private CAT source path; only the ordinary empty-atlas compositor."""
    if (extent not in RENDER_PROFILES.values() or film.titles or film.credit is not None
            or film.glare is not None):
        raise ValueError("CAT emission requires the ordinary empty compositor")
    width, height = extent
    changes = [("titles>100u", "titles>((words-7u)/10u)")]
    if extent != (WIDTH, HEIGHT):
        changes.extend((
            ("id.x>=1920u || id.y>=1080u", f"id.x>={width}u || id.y>={height}u"),
            ("id.y*1920u+id.x", f"id.y*{width}u+id.x"),
            ("titleAtlas[5]!=1920u || titleAtlas[6]!=1080u",
             f"titleAtlas[5]!={width}u || titleAtlas[6]!={height}u"),
        ))
    with meter._batch():
        source = meter._template(ROOT/"shaders/nw13/film_composition.hlsl", changes,
                                 raw_limit=4096, maximum=64*1024)
        return compiler.GeneratedShader(specialization_id="film-composition", entry_point="FilmCompose",
                    target="cs_6_0", family=FAMILY, hlsl=source, source_map=(),
                    root_expression="whole-film overlay", root_node_ids=(), thread_group=(8,8,1))

def uses_reference_lowering(document):
    return (document.semantic_identity().digest == "sha256:v1:95c78a5332aeaa44b5e5bcf17352b63c48863ec1dc107d41b8ece99174bdf891"
                 or reference_delivery(document))


def linked_overlay(film, extent, reference, *, observer=False):
    overlay = overlay_shader(extent,observer=observer)
    if not reference or len(film.titles) > 100:
        # Keep the qualified reference shader byte-identical. The general
        # compositor bounds the table against its actual SRV instead.
        overlay = replace(overlay, hlsl=overlay.hlsl.replace("titles>100u",
                             "titles>((words-7u)/10u)"))
    return overlay


def _capture_linked_film(document, film):
    from nw20_composition import Clip, Composition, _refuse_fx9_linked, _refuse_fx9_materialized

    _refuse_fx9_materialized(document)
    # The actual composition reader emits exact frozen records. Do not admit
    # a direct caller's switching property on routes that plan or lower.
    require(type(film) is Composition, "linked lower requires a captured composition")
    clips = film.clips
    require(type(clips) is tuple, "linked lower requires captured composition clips")
    captured = []
    for clip in clips:
        require(type(clip) is Clip, "linked lower requires captured composition clips")
        source = clip.graph
        _refuse_fx9_linked(source)
        captured.append(replace(clip, graph=source))
    # Own the records downstream; strict source strings themselves are
    # immutable and need not be copied.
    return replace(film, clips=tuple(captured))


def _raster_rows(clips):
    return tuple((clip.target, clip.label, clip.graph) for clip in clips)


def _read_raster_selection(rows):
    from nw06_export import RENDER_OPERATORS
    from nw20_composition import _refuse_fx9_materialized

    selected = {}
    documents = {}
    for i, (target, label, source) in enumerate(rows):
        if source not in documents:
            child, issues = compiler.parse_graph_text(source, source_name=target, _defer_source_admission=True)
            require(child is not None and not issues, f"unusable linked clip: {label}")
            _refuse_fx9_materialized(child)
            documents[source] = child
        child = documents[source]
        if any(node.operator_id in RENDER_OPERATORS for node in child.nodes.values()):
            selected[i] = child
    return selected


def _raster_operator_rows(child):
    return tuple((node.node_id, node.operator_id, node.version) for node in child.nodes.values())


class _RasterSelection(dict):
    """External inspection result; its mutable children are never lowered."""

    __slots__ = ("_origins", "_occurrences", "_source_rows")

    def __init__(self, *args, **kwargs):
        raise ValueError("linked raster selection must come from the source reader")

    def __setattr__(self, name, value):
        raise AttributeError("linked raster reader provenance is immutable")

    def check(self, rows):
        require(tuple((target, source) for target, _, source in rows) == self._source_rows,
                "stale linked raster source")
        require(len(self) == len(self._occurrences), "changed linked raster selection")
        for ordinal, child in self._occurrences:
            require(self.get(ordinal) is child, "changed linked raster selection")
        for child, source, typed in self._origins:
            require(child.source_text == source and _raster_operator_rows(child) == typed,
                    "changed linked raster typed provenance")
        return tuple(self)


def _guard_raster_selection(rows, raster):
    from nw20_composition import _refuse_fx9_materialized

    if type(raster) in (dict, _RasterSelection):
        seen = set()
        for child in raster.values():
            if id(child) not in seen:
                _refuse_fx9_materialized(child)
                seen.add(id(child))
    require(type(raster) is _RasterSelection and hasattr(raster, "_source_rows"),
            "missing linked raster reader provenance")
    return raster.check(rows)


def raster_inputs(film):
    """Inspect raster children for callers; do not expose lowering's children."""
    from nw20_composition import _refuse_fx9_linked

    rows = _raster_rows(film.clips)
    for _, _, source in rows:
        _refuse_fx9_linked(source)
    selected = _read_raster_selection(rows)
    result = dict.__new__(_RasterSelection)
    dict.update(result, selected)
    origins = {}
    for child in selected.values():
        if id(child) not in origins:
            origins[id(child)] = (child, child.source_text, _raster_operator_rows(child))
    object.__setattr__(result, "_origins", tuple(origins.values()))
    object.__setattr__(result, "_occurrences", tuple(selected.items()))
    object.__setattr__(result, "_source_rows", tuple((target, source) for target, _, source in rows))
    return result


def program_roots(selected):
    """Retain the historical single-root return value for all-SDF callers."""
    return list(selected) if isinstance(selected, tuple) else [selected]


def shader_root_ids(initialization):
    """Read the typed pipeline relation, including both graphics stages."""
    result = {}
    for op in initialization:
        if op.opcode == "init.create_pipeline":
            pairs = ((op.operands[0].value, op.operands[1].value),)
        elif op.opcode == "init.create_graphics_pipeline_state":
            pairs = tuple((arg.value, op.operands[2].value) for arg in op.operands[:2])
        else:
            continue
        for shader, root_id in pairs:
            require(shader not in result, "linked shader has competing pipeline ownership")
            result[shader] = root_id
    return result


# Scoped by the authenticated distribution worker. Ordinary CLI and editor stay literal.
_theta_candidate = ContextVar("theta_candidate", default=False)
_TRIPOD_SLOTS = (641, 642, 643, 654, 655)


@contextmanager
def candidate_geometry(target):
    token = _theta_candidate.set(target == "sample.theta")
    try:
        yield
    finally:
        _theta_candidate.reset(token)


def _tripod_cue(document, film, raster, extent):
    if not _theta_candidate.get():
        return None
    closure = [(c.target, c.start, c.end, c.local_start, sha256(c.graph.encode()).hexdigest())
               for c in film.clips]
    require(tuple(extent) in RENDER_PROFILES.values() and len(closure) == 13
            and document.semantic_digest() == film.digest ==
            "sha256:v1:6df33d44f869f61ab8db1404ea3fdcb7c8a1b809957a3a83073d1dce506379d6"
            and sha256(json.dumps(closure).encode()).hexdigest() ==
            "0bc86ec26ac36133e9aab715ffab2f1619dc3ac173b6e4e2958c7c6758c3e9f6"
            and sha256(film.score).hexdigest() ==
            "e73eea5d7ad38561dbd6f6c98679ec2a5fea5aa1652035bab9f0ba1a0ef7a6a5",
            "unexpected Theta candidate master, cue inputs or score")
    cues = [i for i, child in raster.items() for node in child.nodes.values()
            if node.operator_id == "nw.render.retained_passes" and node.version == "16.0.0"]
    require(cues == [7], "expected exactly one Tripod renderer16")
    return cues[0]


def _bind_linked_lowering(render_raster, render_sdf):
    # Only these guarded entries retain the cores. No module-level callable
    # accepts an unchecked "already captured" film or externally built map.
    def lower_program(document,film,atlas,render_extent,*,observer=False,observe_budget=None):
        """Lower an ordinary whole film; preserve the all-SDF program literally."""
        film = _capture_linked_film(document, film)
        raster = _read_raster_selection(_raster_rows(film.clips))
        tripod = _tripod_cue(document, film, raster, render_extent)
        if raster:
            require(not observer, "stock observer requires one SDF scene")
            require(render_extent in RENDER_PROFILES.values(),
                    "linked raster films require a supported FHD/QHD/UHD render profile")
            program = render_raster(film, atlas, render_extent, raster,
                                             observe_budget=observe_budget, tripod=tripod)
            if tripod is not None:
                slots = tuple(i for i, shader in enumerate(program[5], 1)
                              if shader.entry_point == "RetainedV12ProceduralGeometryTableCS")
                require(slots == _TRIPOD_SLOTS, "Theta candidate lost mandatory table shaders")
            return program
        result = render_sdf(document,film,atlas,render_extent,observer=observer)
        _check_linked_parameters(result[1], mixed_glare=False)
        return result


    def _lower_raster_program(document,film,atlas,render_extent,raster,*,observe_budget=None,
                              _neutral_v12_tables=False, tripod=None):
        """Direct raster entry: authorize the supplied roster, not its children."""
        film = _capture_linked_film(document, film)
        rows = _raster_rows(film.clips)
        ordinals = _guard_raster_selection(rows, raster)
        # Values from raster_inputs() escaped to its caller. Never let a mutated
        # parameter, edge, layout, etc. in one of them into CAT or lower; parse
        # from the same private clip strings that will drive both.
        private_raster = _read_raster_selection(rows)
        require(tuple(private_raster) == ordinals, "changed linked raster route")
        return render_raster(film, atlas, render_extent, private_raster,
                                      observe_budget=observe_budget,
                                      _neutral_v12_tables=_neutral_v12_tables, tripod=tripod)


    def _lower_sdf_program(document,film,atlas,render_extent,*,observer=False):
        """Direct ordinary SDF entry; hold one selection of clip sources."""
        return render_sdf(document, _capture_linked_film(document, film),
                                   atlas, render_extent, observer=observer)


    def _catalog_retained_link_slice(document, film, atlas):
        """Private FHD source-only trial under the existing stock catalog."""
        film = _capture_linked_film(document, film)
        require(not film.titles and film.credit is None and film.glare is None,
                "CAT retained slice requires an empty-atlas linked film")
        raster = _read_raster_selection(_raster_rows(film.clips))
        require(raster,"CAT retained slice requires linked raster")
        # No new dedup semantics: the legacy route remains unchanged, and
        # this private slice rejects ambiguous equal-body/different owners.
        names = {}
        for ordinal in raster:
            clip=film.clips[ordinal]
            require(names.setdefault(clip.graph,clip.target)==clip.target,
                    "CAT retained slice ambiguous source owner")
        rows=[]
        program=render_raster(film,atlas,(WIDTH,HEIGHT),raster,_metered_rows=rows)
        return program,tuple(rows)


    def _catalog_production_candidate(document):
        """One private FHD source link from captured peers; never a publication."""
        from nw06_catalog_recognition import _recognize
        import nw20_composition as composition

        recognition=_recognize(document)
        require(recognition.route=="typed-candidate","unsupported private CAT source roster")
        _require_catalog_emitters(recognition)
        film=composition._read(document,_catalog=recognition)
        require(not film.titles and film.credit is None and film.glare is None,
                "CAT linked mode supports only the ordinary empty-atlas film")
        peers={peer.name:peer for peer in recognition.peers}
        typed={ordinal:peers[clip.target] for ordinal,clip in enumerate(film.clips)}
        raster={ordinal:peer.graph for ordinal,peer in typed.items() if peer.kind.startswith("raster")}
        _catalog_preflight_owners(film,typed,raster)
        captured=[]
        program=render_raster(film,overlay_atlas(film),(WIDTH,HEIGHT),raster,
                              _metered_rows=[],_typed=typed,observe_budget=captured.append)
        require(len(captured)==1 and captured[0]["version"]==3,"missing typed CAT link receipt")
        from nw06_catalog_link_receipt import verify
        receipt=captured[0]
        receipt["independent_link_owners"]=verify(program,film,typed,receipt)
        return program,receipt


    return lower_program, _lower_raster_program, _lower_sdf_program, _catalog_retained_link_slice, _catalog_production_candidate


def _catalog_preflight_owners(film,typed,raster):
    names={}
    for ordinal,peer in typed.items():
        clip=film.clips[ordinal]
        require(peer.name==clip.target and clip.graph is peer.graph.source_text,
                "CAT source bank identity changed")
        if ordinal in raster:
            require(names.setdefault(clip.graph,clip.target)==clip.target,
                    "CAT candidate ambiguous source owner")
        else:
            require(clip.graph not in names,
                    "CAT private roster requires distinct occurrence-specific SDF source")
            names[clip.graph]=clip.target


def _read_catalog_owner(typed, ordinal, rows, extent):
    from nw20_composition import _admit_linked_graph
    peer=typed[ordinal]
    duration,materialized=_admit_linked_graph(peer.graph,*extent,catalog=True)
    require(all(0<=c.local_start<c.local_start+c.end-c.start<=duration for c in rows),
            "CAT authored window exceeds one admitted source owner")
    return peer,materialized


class _LinkedParameterLedger(list):
    """Charge the final retained parameters before transferring each record."""
    def __init__(self):
        super().__init__()
        self.bytes=6
        self.cage_bytes=0

    def append(self, record):
        import nwp_raster_cage as cage
        size=nwp.parameter_section_bytes((record,))-6
        packed=len(record.value) if record.type in cage.TYPES else 0
        require(len(self)<nwp.MAX_RECORD_COUNT and size<=nwp.MAX_LINKED_FILM_PARAMETER_BYTES-self.bytes
                and packed<=cage.MAX_PAYLOAD_BYTES-self.cage_bytes,
                "CAT linked retained PARM or cage payload exceeds packet bounds")
        super().append(record)
        self.bytes+=size
        self.cage_bytes+=packed


def _require_catalog_emitters(recognition):
    # Fail before the first semantic reader, cage bake or HLSL allocation.
    # Family and actual connected nodes, never filename, elect producers.
    import nw06_frame_color_source
    from nw06_catalog_recognition import _RENDER
    sdf={"nw.render.present","nw.shader.film","nw.render.film","nw.geom.library",
         "nw.geom.box","nw.geom.subtract","nw.geom.translate","nw.geom.scale","nw.geom.rotate"}
    for peer in recognition.peers:
        child=peer.graph
        require(not nw06_frame_color_source.marked(child)
                and all(n.history is None for n in child.nodes.values()),
                "unsupported private CAT stateful or FrameColor source")
        if peer.kind=="sdf-candidate":
            require(all(n.operator_id in sdf and n.version=="1.0.0" for n in child.nodes.values()),
                    "unsupported private CAT film emitter")
            root,=(n for n in child.nodes.values() if n.operator_id=="nw.shader.film")
            # Geometry stays in typed source nodes; the existing Walk FX2
            # carries 174599 bytes of packed scene/timing inputs. Do not
            # confuse those with text inserted into HLSL.
            require(set(root.params)=={"production","scene"} and
                    all(len(root.params[k])==1 and compiler.generated_source_bytes(root.params[k][0])<=limit
                        for k,limit in (("production",8*1024),("scene",192*1024))),
                    "private CAT film source input exceeds bounded emitter roster")
        else:
            require(peer.kind.startswith("raster") and peer.kind[6:] in _RENDER,
                    "unsupported private CAT raster emitter")


def _check_linked_parameters(parameters, *, mixed_glare):
    flags = nwp.linked_film_flags(parameters, mixed_glare=mixed_glare)
    linked_film = bool(flags & nwp.LINKED_FILM_EXTENSION_FLAG)
    bound = nwp.MAX_LINKED_FILM_PARAMETER_BYTES if linked_film else nwp.MAX_SECTION_BYTES
    require(nwp.parameter_section_bytes(parameters) <= bound,
            f"complete linked-film PARM exceeds its selected {bound}-byte format bound")
    nwp.check_geometry_recipe_parameter_budget(parameters, linked_film=linked_film)
    nwp.check_cage_parameter_budget(parameters, linked_film=linked_film)
    nwp.check_stencil_parameter_budget(parameters, linked_film=linked_film)

def _glare_prefix(extent):
    width, height = extent
    return f"#define FRAME_WIDTH {width}u\n#define FRAME_HEIGHT {height}u\n"


def glare_source_reservation(extent):
    roles = len(glare_wire.STAGES)
    return roles * (len(_glare_prefix(extent)) + GLARE_SHADER.stat().st_size), roles


def _linked_glare(first, extent, *, template_limit=None):
    width, height = extent
    prefix = _glare_prefix(extent)
    if template_limit is None:
        template = GLARE_SHADER.read_text(encoding="utf-8")
    else:
        with GLARE_SHADER.open("rb") as stream:
            raw = stream.read(template_limit + 1)
        require(len(raw) <= template_limit, "linked Glare source exceeds its reservation")
        template = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    source = prefix + template
    shaders=tuple(compiler.GeneratedShader(specialization_id=f"global-glare.{entry}",entry_point=entry,
                  target="cs_6_0",family=FAMILY,hlsl=source,source_map=(),root_expression="whole-film glare",
                  root_node_ids=(),thread_group=(8,8,1)) for entry in glare_wire.STAGES)
    commands=[ins("frame.global_clock"),root(),constants(),table(1,OUTPUT),table(2,glare_wire.RESOURCE),
              table(3,PREPARED),barrier(OUTPUT),barrier(PREPARED)]
    for index in range(len(shaders)):
        if index:
            commands.append(barrier(PREPARED))
        commands.append(dispatch(glare_wire.groups(index,width,height),first+index))
    return shaders,commands


def _attach_glare(film,extent,resources,parameters,generated,blocks,maximum,
                  *,raster=(),observer=False,reference=False,source_plan=None):
    """One shared post bank, only after intersecting complete SDF bodies."""
    if film.glare is None:
        return maximum,set()
    require(not observer and not reference and film.glare.active_in(0,film.score_end),
            "glare requires an ordinary production interval and resolved source owner")
    selected={i for i,clip in enumerate(film.clips) if film.glare.active_in(clip.start,clip.end)}
    require(selected and not selected.intersection(raster),
            "glare must intersect SDF cues and cannot overlap a raster cue")
    value=film.glare.wire()
    require(glare_wire.read(value)==film.glare,"glare cannot round-trip its immutable controls")
    maximum=max(maximum,glare_wire.scratch_bytes(*extent))
    require(maximum<=nwp.MAX_BUFFER_BYTES,"glare display copy and ordered work ranges exceed the shared workspace")
    if source_plan is None:
        shaders, commands = _linked_glare(len(generated) + 1, extent)
    else:
        reservation = source_plan.reservation("glare")
        template_limit = reservation.source_bytes // reservation.roles - len(_glare_prefix(extent))
        with source_plan.preparing("glare"):
            shaders, commands = _linked_glare(len(generated) + 1, extent, template_limit=template_limit)
        require(tuple(shader.entry_point for shader in shaders) == glare_wire.STAGES,
                "linked Glare role order differs from its fixed reservation")
        source_plan.accept("glare", shaders)
    resources.append(gpu_buffer(glare_wire.RESOURCE,"input","DXGI_FORMAT_R32_UINT","srv",len(value)))
    parameters.append(param(glare_wire.RESOURCE,glare_wire.PARAMETER,glare_wire.TYPE,value))
    generated.extend(shaders)
    for index in sorted(selected):
        blocks[index].extend(commands)
    return maximum,selected


def _accept_selected_retained_roles(source_plan, ordinal, roles, meter, entries, rows):
    # Independent consumer observes the actual ordinary owned role records
    # before relocation; source_plan still checks *all* child roles and the
    # complete linked aggregate. A partial producer never replaces it.
    selected=tuple(role for role in roles if role.entry_point in entries)
    actual=sum(compiler.generated_source_bytes(role.hlsl) for role in selected)
    require(selected and actual==meter.retained,"CAT linked selected source charges differ")
    prefix=source_plan.actual_bytes
    source_plan.accept(ordinal,roles)
    rows.append((ordinal,prefix,len(selected),actual,
                 source_plan.actual_bytes-prefix,meter.peak_scratch,meter.peak_metadata))


def _lower_captured_raster(film,atlas,render_extent,raster,*,observe_budget=None,
                           _neutral_v12_tables=False,tripod=None,_metered_rows=None,_typed=None):
    """Relocate leaf records privately owned by one checked invocation."""
    from nw06_export import raster_backend
    import nwp_retained
    import nw06_retained_geometry_recipe as recipe
    import nwp_raster_multipart as multipart
    import nwp_raster_grouped as grouped
    import nwp_raster_hierarchy as hierarchy
    import nwp_raster_cage as cage
    from nw06_raster_hierarchy_catalog import make_plan, _make_plan

    source_plan=(make_plan(film,raster,render_extent) if _typed is None
                 else _make_plan(film,raster,render_extent,_typed=_typed))
    if _metered_rows is not None:
        require(source_plan is not None and tripod is None and not _neutral_v12_tables,
                "CAT retained slice needs the existing ordinary hierarchy plan")
        from nw06_catalog_emission import _SourceMeter
        from nw06_raster_hierarchy_catalog import MASTER_SOURCE_LIMIT, is_hierarchy
        from nw06_raster_hierarchy_program import _lower_image_argument_slice
        from nw06_raster_hierarchy_scene import read_scene
    if _typed is not None:
        from nw06_catalog_link_receipt import (expected_leaf_roots, expected_shared_roots,
                                               expected_leaf_wiring, expected_shared_frame)
    if source_plan is not None and observe_budget is not None and _typed is None:
        observe_budget(source_plan.receipt())
    width,height=render_extent
    resources=[gpu_buffer(1,"params","DXGI_FORMAT_R32G32B32A32_FLOAT","cbv",compiler.PARAMETER_BUFFER_BYTES),
               gpu_buffer(OUTPUT,"output","DXGI_FORMAT_R32_UINT","uav",16*width*height),
               gpu_buffer(ATLAS,"input","DXGI_FORMAT_R32_UINT","srv",len(atlas))]
    parameters=[] if _typed is None else _LinkedParameterLedger()
    for record in (param(1,"time","uint",bytes(4),"frame"),
                   param(2,"nw05.present.width","uint",struct.pack("<I",width)),
                   param(3,"nw05.present.height","uint",struct.pack("<I",height)),
                   param(4,"nw13.film.duration_ticks","uint",struct.pack("<I",film.end)),
                   param(ATLAS,f"nw.buffer.init.{ATLAS}","film_overlay_v1",atlas)):
        parameters.append(record)
    roots=[nwp.RootSignatureRecord(1,FAMILY,compiler.ROOT_SIGNATURE_CONVENTION,7,
                                  nwp.make_root_signature_blob(FAMILY,BINDINGS),BINDINGS)]
    generated,blocks,raster_init,legacy_shaders=[],[],[],[]
    banks={}
    # Keep the existing SDF resource identity for each occurrence. Raster
    # allocations occupy a disjoint namespace independent of source-local IDs.
    next_resource=16+len(film.clips)
    maximum=0
    for ordinal,clip in enumerate(film.clips):
        if ordinal not in raster:
            resource=16+ordinal
            if _typed is not None:
                # The finite plan and all source identities exist before any
                # semantic work. This occurrence alone retains a scene.
                owned=_read_catalog_owner(_typed,ordinal,(clip,),render_extent)
            with source_plan.preparing(ordinal) if source_plan is not None else nullcontext():
                options=dict(partition_stack=False,near_first=False,height_cache=False,
                             pre_height_cache=False,portable_scene=True)
                if _typed is None:
                    data,scratch,shaders,frame=scene_program(
                        clip,ordinal,resource,len(generated)+1,render_extent,**options)
                else:
                    data,scratch,shaders,frame=_scene_program(
                        clip,ordinal,resource,len(generated)+1,render_extent,_catalog=owned,**options)
            if _typed is not None:
                del owned
            if source_plan is not None:
                source_plan.accept(ordinal,shaders)
            if _typed is not None:
                entry=source_plan.accepted[source_plan.reservation(ordinal).identity]
                entry["pipeline_root_receipt"]=expected_shared_roots(roots[0],shaders)
                entry["typed_wiring"]=expected_shared_frame(frame)
            resources.append(gpu_buffer(resource,"input","DXGI_FORMAT_R32_UINT","srv",len(data)))
            parameters.append(param(resource,f"nw.buffer.init.{resource}","film_scene_v1",data))
            maximum=max(maximum,scratch)
            legacy_shaders.extend(range(len(generated)+1,len(generated)+len(shaders)+1))
            generated.extend(shaders)
            blocks.append(frame)
            continue
        key=(clip.graph,render_extent)
        if key not in banks:
            child=raster[ordinal]
            meter=None
            if _typed is not None:
                owner_slots=source_plan.reservation(ordinal).occurrences
                require(source_plan.active is None,"CAT cannot overlap live semantic banks")
                _,owned=_read_catalog_owner(_typed,ordinal,tuple(film.clips[n] for n in owner_slots),render_extent)
                if is_hierarchy(child):
                    source_plan.refine(ordinal,owned.forecast)
            with source_plan.preparing(ordinal) if source_plan is not None else nullcontext():
                if ordinal == tripod:
                    import nw06_retained
                    import nw06_retained_v12_program
                    leaf = nw06_retained_v12_program._lower_typed_transport(
                        child, nw06_retained.read(child), render_extent)
                elif _neutral_v12_tables:
                    import nw06_retained
                    import nw06_retained_v12_program
                    leaf=nw06_retained_v12_program._lower_typed_for_neutral(
                        child,nw06_retained.read(child),render_extent)
                elif _metered_rows is not None and is_hierarchy(child):
                    # Only the implemented argument and image cohorts
                    # reserve against remaining actual retained source.
                    meter=_SourceMeter(retained_limit=MASTER_SOURCE_LIMIT-source_plan.actual_bytes)
                    if _typed is None:
                        leaf=_lower_image_argument_slice(read_scene(child),child,render_extent,meter)
                    else:
                        leaf=_lower_image_argument_slice(owned,child,render_extent,meter)
                elif _typed is not None:
                    import nw06_raster
                    leaf=nw06_raster._lower_admitted_raster(child,owned,render_extent)
                else:
                    leaf=raster_backend(child).lower_program(child, extent=render_extent)
            if _typed is not None:
                del owned
            if source_plan is not None:
                roles=[row.generated for row in leaf.shaders]
                if meter is None:
                    source_plan.accept(ordinal,roles)
                else:
                    _accept_selected_retained_roles(source_plan,ordinal,roles,meter,
                          {"RasterArgumentsCS","RasterImageCS"},_metered_rows)
            require(leaf.parameters and leaf.parameters[0]==parameters[0]
                    and not any(p.name.startswith("nw06.params.") for p in leaf.parameters),
                    "linked raster leaf must use the shared first time parameter without a scalar bank")
            local={r.resource_id:r for r in leaf.resources}
            require(leaf.clock_id!=leaf.output_id
                    and local.get(leaf.clock_id)==replace(resources[0],resource_id=leaf.clock_id)
                    and local.get(leaf.output_id)==replace(resources[1],resource_id=leaf.output_id),
                    "linked raster clock/output aliases differ from the master")
            if _typed is not None:
                entry=source_plan.accepted[source_plan.reservation(ordinal).identity]
                entry["pipeline_root_receipt"]=expected_leaf_roots(leaf,len(roots))
                entry["typed_wiring"]=expected_leaf_wiring(leaf,len(roots),len(generated),next_resource)
            resource_ids={leaf.clock_id:1,leaf.output_id:OUTPUT}
            for record in leaf.resources:
                if record.resource_id in resource_ids:
                    continue
                resource_ids[record.resource_id]=next_resource
                resources.append(replace(record,resource_id=next_resource))
                next_resource+=1
            root_ids={r.root_signature_id:len(roots)+i+1 for i,r in enumerate(leaf.roots)}
            roots.extend(replace(r,root_signature_id=root_ids[r.root_signature_id]) for r in leaf.roots)
            shader_ids={s.shader_id:len(generated)+i+1 for i,s in enumerate(leaf.shaders)}
            generated.extend(replace(s.generated,specialization_id=f"cue_{ordinal:02d}.{s.generated.specialization_id}")
                             for s in leaf.shaders)
            parameter_ids={leaf.parameters[0].parameter_id:1}
            leaf_parameters_by_id={p.parameter_id:p for p in leaf.parameters}
            for parameter in leaf.parameters[1:]:
                if parameter.type in nwp_retained.V12_RECIPE_TYPES:
                    import nwp_retained_v12 as retained_v12
                    recipe_id=resource_ids[parameter.parameter_id]
                    parameter_ids[parameter.parameter_id]=recipe_id
                    parameters.append(replace(parameter,parameter_id=recipe_id,name=f'{nwp_retained.PREFIX}{recipe_id}',
                                              value=retained_v12.relocate_recipe(
                                                  parameter,resource_ids,parameters=leaf_parameters_by_id)))
                    continue
                if parameter.type == nwp_retained.spatial.TYPE:
                    recipe_id = resource_ids[parameter.parameter_id]
                    parameter_ids[parameter.parameter_id] = recipe_id
                    parameters.append(replace(parameter,parameter_id=recipe_id,name=f'{nwp_retained.PREFIX}{recipe_id}',
                        value=nwp_retained.spatial.relocate(parameter.value,resource_ids)))
                    continue
                if parameter.type in nwp_retained.SHELL_IMAGE_TYPES:
                    import nwp_retained_v8
                    recipe_id=resource_ids[parameter.parameter_id]
                    parameter_ids[parameter.parameter_id]=recipe_id
                    parameters.append(replace(parameter,parameter_id=recipe_id,name=f'{nwp_retained.PREFIX}{recipe_id}',
                        value=nwp_retained_v8.relocate_recipe(parameter.value,resource_ids,parameter.type)))
                    continue
                if parameter.type == nwp_retained.PROTOTYPE_TYPE:
                    import nw06_retained_prototype as prototype
                    packet = prototype.decode(parameter.value)
                    prototype_id = resource_ids[parameter.parameter_id]
                    parameter_ids[parameter.parameter_id] = prototype_id
                    payload = bytearray(parameter.value)
                    struct.pack_into("<I", payload, 8, resource_ids[packet.owner])
                    parameters.append(replace(parameter, parameter_id=prototype_id,
                        name=f"{nwp_retained.PREFIX}{prototype_id}", value=bytes(payload)))
                    continue
                if parameter.type in recipe.TYPES:
                    recipe_id = resource_ids[parameter.parameter_id]
                    parameter_ids[parameter.parameter_id] = recipe_id
                    parameters.append(replace(parameter, parameter_id=recipe_id,
                                              name=f"{nwp_retained.PREFIX}{recipe_id}",
                                              value=recipe.relocate(parameter.value, resource_ids)))
                    continue
                import nwp_raster_mesh_topology as topology
                if parameter.type == topology.TYPE:
                    payload_id = resource_ids[parameter.parameter_id]
                    parameter_ids[parameter.parameter_id] = payload_id
                    parameters.append(replace(parameter, parameter_id=payload_id,
                        name=topology.PREFIX + str(payload_id), value=topology.relocate(parameter, resource_ids)))
                    continue
                if parameter.type == grouped.STENCIL_TYPE:
                    payload_id = resource_ids[parameter.parameter_id]
                    parameter_ids[parameter.parameter_id] = payload_id
                    parameters.append(replace(parameter, parameter_id=payload_id,
                        name=f"{grouped.PREFIX}{payload_id}", value=grouped.relocate_stencil(parameter, resource_ids)))
                    continue
                if parameter.type in cage.TYPES:
                    payload_id = resource_ids[parameter.parameter_id]
                    parameter_ids[parameter.parameter_id] = payload_id
                    parameters.append(replace(parameter, parameter_id=payload_id,
                                              name=f"{grouped.PREFIX}{payload_id}"))
                    continue
                if parameter.type == multipart.TYPE:
                    wire = multipart
                elif parameter.type == hierarchy.TYPE:
                    wire = hierarchy
                elif parameter.type in grouped.TYPES:
                    wire = grouped
                elif parameter.type in nwp_retained.TYPES:
                    wire = nwp_retained
                else:
                    continue
                options = {"table_type": parameter.type} if wire is grouped else {}
                table_id,payload=wire.relocate(parameter.value,resource_ids,root_ids,shader_ids,**options)
                parameter_ids[parameter.parameter_id]=table_id
                parameters.append(replace(parameter,parameter_id=table_id,name=f"{wire.PREFIX}{table_id}",value=payload))
            maps={"resource_ref":resource_ids,"root_signature_ref":root_ids,"shader_ref":shader_ids,
                  "parameter_ref":parameter_ids}
            def relocate(op):
                args=[]
                for arg in op.operands:
                    mapping=maps.get(arg.type)
                    require(mapping is None or arg.value in mapping,
                            f"unowned typed reference in raster leaf: {op.opcode}")
                    args.append(replace(arg,value=mapping[arg.value]) if mapping is not None else arg)
                return replace(op,operands=tuple(args))
            for op in leaf.initialization:
                if (op.opcode=="init.create_resource" and op.operands[0].value in (leaf.clock_id,leaf.output_id)):
                    continue
                raster_init.append(relocate(op))
            body=tuple(relocate(op) for op in leaf.frame_body)
            require(body and body[0]==ins("frame.set_timeline",("u32",1),("u64",0))
                    and not any(op.opcode=="frame.present" for op in body),
                    "linked raster body must own its local clock and leave Present to the master")
            banks[key]=(body,leaf.duration,leaf.projection_windows)
            if _typed is not None:
                del leaf, leaf_parameters_by_id
        if source_plan is not None:
            source_plan.reused(ordinal)
        body,duration,projection_windows=banks[key]
        local_end=clip.local_start+clip.end-clip.start
        require(0<=clip.local_start<local_end<=duration,
                "linked raster cue exceeds its source duration")
        # Player supplies raw effective local Tick, and the track restores
        # absolute time from its own anchor. On every nonempty intersection
        # the two affine origins must match; gaps do not read a track clock.
        for window in projection_windows:
            first=max(clip.local_start,window.local_begin)
            past=min(local_end,window.local_end)
            if first<past:
                require(clip.start-clip.local_start==window.master_begin-window.local_begin,
                        f"linked raster projection clock origin mismatch for {clip.node} "
                        f"on local ticks [{first},{past})")
        blocks.append([select(clip.start,clip.end,clip.local_start),*body])
    before_glare=len(generated)
    maximum,glare_cues=_attach_glare(film,render_extent,resources,parameters,generated,blocks,maximum,
                                    raster=raster,source_plan=source_plan)
    legacy_shaders.extend(range(before_glare+1,len(generated)+1))
    legacy_resources=[r for r in resources if r.pass_family==FAMILY]
    if any(p.type=="film_scene_v1" for p in parameters):
        prepared=gpu_buffer(PREPARED,"film_prepared","DXGI_FORMAT_R32_UINT","uav",maximum,1)
        resources.insert(2,prepared)
        legacy_resources.insert(2,prepared)
    with source_plan.preparing("compositor") if source_plan is not None else nullcontext():
        if _metered_rows is None:
            overlay=linked_overlay(film,render_extent,False)
        else:
            meter=_SourceMeter(retained_limit=MASTER_SOURCE_LIMIT-source_plan.actual_bytes)
            overlay=_catalog_empty_compositor(film,render_extent,meter)
    if source_plan is not None:
        if _metered_rows is None:
            source_plan.accept("compositor",[overlay])
        else:
            _accept_selected_retained_roles(source_plan,"compositor",[overlay],meter,{"FilmCompose"},_metered_rows)
    if _typed is not None:
        source_plan.accepted[source_plan.reservation("compositor").identity]["pipeline_root_receipt"] = (
            expected_shared_roots(roots[0],(overlay,)))
    generated.append(overlay)
    legacy_shaders.append(len(generated))
    init=[ins("init.create_resource",("resource_ref",r.resource_id)) for r in legacy_resources]
    init.append(ins("init.create_root_signature",("root_signature_ref",1)))
    init.extend(ins("init.upload_resource",("resource_ref",r.resource_id)) for r in legacy_resources
                if r.resource_id not in (OUTPUT,PREPARED))
    init.extend(ins("init.create_pipeline",("shader_ref",i),("root_signature_ref",1)) for i in legacy_shaders)
    init.extend(raster_init)
    if film.credit is not None:
        blocks.append([select(film.score_end,film.end,0),ins("frame.set_timeline",("u32",1),("u64",0))])
    titles=[ins("frame.global_clock"),root(),constants(),table(1,OUTPUT),table(2,ATLAS),
            barrier(OUTPUT),dispatch(((width+7)//8,(height+7)//8,1),len(generated)),
            ins("frame.present",("resource_ref",OUTPUT))]
    frame=[op for index,block in enumerate(blocks) for op in (*block,*titles[4 if index in glare_cues else 0:])]
    if any(parameter.type in cage.TYPES or parameter.type in (grouped.GENERATED_TYPE, nwp_retained.abi.V7_TABLE_TYPE,
            nwp_retained.abi.V8_TABLE_TYPE, nwp_retained.abi.V9_TABLE_TYPE, nwp_retained.abi.V10_TABLE_TYPE, nwp_retained.abi.V11_TABLE_TYPE, nwp_retained.abi.V12_TABLE_TYPE) for parameter in parameters):
        # A re-entry reuses its bank, but adds its entire command block to FRAM.
        sections = ((nwp.SECTION_RESOURCES, resources), (nwp.SECTION_PARAMETERS, parameters),
                    (nwp.SECTION_INITIALIZATION, init), (nwp.SECTION_FRAME, frame),
                    (nwp.SECTION_ROOT_SIGNATURES, roots), (nwp.SECTION_SHADERS, generated))
        for section, records in sections:
            require(len(records) <= nwp.MAX_RECORD_COUNT,
                    f"linked indexed bank section {section.strip()} has {len(records)} records, "
                    f"exceeding {nwp.MAX_RECORD_COUNT}")
    _check_linked_parameters(parameters, mixed_glare=film.glare is not None)
    if source_plan is not None:
        receipt=source_plan.finish(dict(RES=len(resources),PARM=len(parameters),INIT=len(init),
                                        FRAM=len(frame),RSIG=len(roots),SHDR=len(generated)))
        if _typed is not None:
            require(parameters.bytes==nwp.parameter_section_bytes(parameters),
                    "CAT retained PARM record ledger differs")
            receipt.update(actual_parameter_bytes=parameters.bytes,actual_cage_bytes=parameters.cage_bytes)
        if observe_budget is not None:
            observe_budget(receipt)
    return resources,parameters if _typed is None else list(parameters),init,frame,tuple(roots),generated,maximum


def _lower_captured_sdf(document,film,atlas,render_extent,*,observer=False):
    """Deterministic scene/frame lowering of the private checked records."""
    if observer:
        require(atlas==overlay_atlas(film,render_extent,observer=True),"observer requires its empty CFA1 atlas")
    width,height=render_extent
    # Match the existing reference promotion and ordinary portable scene policy.
    reference=uses_reference_lowering(document)
    resources=[
        gpu_buffer(1,"params","DXGI_FORMAT_R32G32B32A32_FLOAT","cbv",compiler.PARAMETER_BUFFER_BYTES),
        gpu_buffer(OUTPUT,"output","DXGI_FORMAT_R32_UINT","uav",16*width*height),
        gpu_buffer(ATLAS,"input","DXGI_FORMAT_R32_UINT","srv",len(atlas)),
    ]
    parameters=[
        param(1,"time","uint",bytes(4),"frame"),
        param(2,"nw05.present.width","uint",struct.pack("<I",width)),
        param(3,"nw05.present.height","uint",struct.pack("<I",height)),
        param(4,"nw13.film.duration_ticks","uint",struct.pack("<I",film.end)),
        param(ATLAS,f"nw.buffer.init.{ATLAS}","film_overlay_v1",atlas),
    ]
    generated,blocks,maximum=[],[],0
    for i,clip in enumerate(film.clips):
        resource=16+i
        # Only the ordinary whole-film exporter enables the shipping
        # promotion; fixed-baseline diagnostic replays keep the old source.
        # Ordinary films choose one portable scene encoding across build hosts;
        # preserve the already qualified reference's native scene bytes.
        data,scratch,shaders,frame=scene_program(
            clip,i,resource,len(generated)+1,render_extent,partition_stack=reference,
            near_first=reference,height_cache=reference,pre_height_cache=reference,portable_scene=not reference,
            observer=observer)
        resources.append(gpu_buffer(resource,"input","DXGI_FORMAT_R32_UINT","srv",len(data)))
        parameters.append(param(resource,f"nw.buffer.init.{resource}","film_scene_v1",data))
        maximum=max(maximum,scratch)
        generated.extend(shaders)
        blocks.append(frame)
    maximum,glare_cues=_attach_glare(film,render_extent,resources,parameters,generated,blocks,maximum,
                                    observer=observer,reference=reference)
    resources.insert(2,gpu_buffer(PREPARED,"film_prepared","DXGI_FORMAT_R32_UINT","uav",maximum,1))
    overlay = linked_overlay(film,render_extent,reference,observer=observer)
    generated.append(overlay)

    selected=nwp.RootSignatureRecord(1,FAMILY,compiler.ROOT_SIGNATURE_CONVENTION,7,
                                     nwp.make_root_signature_blob(FAMILY,BINDINGS),BINDINGS)
    init=[ins("init.create_resource",("resource_ref",r.resource_id)) for r in resources]
    init.append(ins("init.create_root_signature",("root_signature_ref",1)))
    init.extend(ins("init.upload_resource",("resource_ref",r.resource_id))
                for r in resources if r.resource_id not in (OUTPUT,PREPARED))
    init.extend(ins("init.create_pipeline",("shader_ref",i),("root_signature_ref",1))
                for i in range(1,len(generated)+1))
    if film.credit is not None:
        blocks.append([select(film.score_end,film.end,0),ins("frame.set_timeline",("u32",1),("u64",0))])
    titles=[ins("frame.global_clock"),root(),constants(),table(1,OUTPUT),table(2,ATLAS),
            barrier(OUTPUT),dispatch(((width+7)//8,(height+7)//8,1),len(generated)),
            ins("frame.present",("resource_ref",OUTPUT))]
    frame=[insn for index,block in enumerate(blocks) for insn in (*block,*titles[4 if index in glare_cues else 0:])]

    return resources,parameters,init,frame,selected,generated,maximum


(lower_program, _lower_raster_program, _lower_sdf_program, _catalog_retained_link_slice,
 _catalog_production_candidate) = _bind_linked_lowering(_lower_captured_raster, _lower_captured_sdf)
del _bind_linked_lowering, _lower_captured_raster, _lower_captured_sdf


def compile_whole(document,film,atlas,*,dxc,cache_dir,optimization,allow_unpinned_dxc,stage,
                  render_extent=(WIDTH,HEIGHT),stats=None,observer=False):
    if observer:
        _require_observer(film,render_extent)
    else:
        require(render_extent in RENDER_PROFILES.values(),"unsupported whole-film output raster")
    width,height=render_extent
    resources,parameters,init,frame,selected,generated,maximum=lower_program(
        document,film,atlas,render_extent,observer=observer)
    for shader in generated:
        nw13_film.film_point_shadow_casters.require_common_shader(shader,optimization)
        nw13_film.film_convex_fields.require_shader(shader,optimization)
    roots=program_roots(selected)
    root_ids=shader_root_ids(init)
    binary=compiler.resolve_dxc(dxc)
    if not binary:
        raise compiler.CompilerError("whole-film export requires offline DXC")
    version=compiler.query_dxc_version(binary)
    pin=compiler.load_pinned_dxc_version(ROOT)
    if not allow_unpinned_dxc and pin not in version:
        raise compiler.CompilerError(f"DXC version {version!r} does not match pinned {pin!r}")
    identity=document.semantic_identity()
    if identity.is_test:
        raise compiler.CompilerError("whole-film export requires the native canonical graph identity")
    # A relocation does not change compiled content for the exact shipped
    # graph. Historical regression/edit probes in its source project keep
    # their existing qualification checks; independent projects use stock lowering.
    reference = uses_reference_lowering(document)

    # One compilation transaction; reusable identical entry/source pairs
    # compile once, against a scoped deterministic DXC/cache identity.
    keys=[(s.hlsl_sha256,s.entry_point,s.target) for s in generated]
    fingerprint={
        "graph":identity.digest,"dxil":version,"optimization":optimization,
        "scenes":[c.sources for c in film.clips],
        "shaders":keys,"overlay_sha256":sha256(atlas).hexdigest(),
        "score_sha256":sha256(film.score).hexdigest(),
    }
    import nw06_retained_geometry_recipe as recipe
    recipes = recipe.fingerprint_entries(parameters, roots, init)
    if recipes:
        fingerprint[recipe.FINGERPRINT_KEY] = recipes
    if any(p.type == "retained_prototype_v1" for p in parameters):
        from nw06_retained_surface_program import fingerprint_entries
        fingerprint["retained_prototypes_v1"] = fingerprint_entries(parameters, roots, init)
    if any(p.type in ("retained_draws_v8", "retained_draws_v9", "retained_draws_v10", "retained_draws_v11") for p in parameters):
        from nw06_retained_composition_program import fingerprint_entries, FINGERPRINT_KEY
        fingerprint[FINGERPRINT_KEY] = fingerprint_entries(parameters)
    import nwp_retained
    if any(p.type==nwp_retained.abi.V12_TABLE_TYPE for p in parameters):
        from nw06_retained_v12_program import fingerprint_entries, FINGERPRINT_KEY
        fingerprint[FINGERPRINT_KEY]=fingerprint_entries(parameters)
    import nwp_raster_grouped as grouped
    stencils = grouped.stencil_fingerprints(parameters, roots, init)
    if stencils:
        fingerprint[grouped.STENCIL_FINGERPRINT] = stencils
    import nwp_raster_mesh_topology as topology
    mesh_tables = topology.fingerprints(parameters, roots, init)
    if mesh_tables:
        fingerprint[topology.FINGERPRINT] = mesh_tables
    promoted=False
    if reference and render_extent==RENDER_PROFILES["2160p"] and optimization=="O2":
        import nw21_whole_uhd_promotion as measured
        generated,promoted=measured.specialize(generated,fingerprint,frame,resources,parameters)
        if promoted:
            keys=[(s.hlsl_sha256,s.entry_point,s.target) for s in generated]
            fingerprint["shaders"]=keys
    unique={k:s for k,s in zip(keys,generated,strict=True)}
    cache=compiler.ShaderCache(cache_dir)
    def compile_entry(pair):
        i,(key,shader)=pair
        meta={"whole_film_shader_cache":1,"dxc":version,"optimization":optimization,"hlsl":key[0],
              "entry":shader.entry_point,"target":shader.target}
        stamp=sha256(nwp.canonical_json_bytes(meta)).hexdigest()
        cached=cache.lookup(stamp,meta)
        if cached is not None:
            try:
                status=compiler.validate_dxil_container(cached,reject_debug_reflection=True)
                if status.get("shader_model")==shader.target and not status.get("is_test_container"):
                    return key,cached,True
            except Exception:
                pass
            cache.invalidate(stamp)
        printed=compiler.compile_generated_shader(shader,stage/f"shader-{i}.dxil",dxc_executable=binary,
               optimization=optimization,pinned_dxc_version=pin,allow_unpinned_dxc=allow_unpinned_dxc)
        data=printed["blob"]
        cache.store(stamp,data,meta)
        return key,data,False
    # A hosted child must consume only its parent-owned CPU/RAM allocation.
    # Preserve the ordinary local default and exact shader cache semantics.
    workers = 2
    if os.environ.get("GITHUB_ACTIONS") == "true":
        from ci.runner_budget import hosted_build_slots
        workers = hosted_build_slots()
    workers = min(workers, max(1, len(unique)))
    print(f"Whole-film DXC allocation: workers={workers} unique={len(unique)}", file=sys.stderr, flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results=list(pool.map(compile_entry,enumerate(unique.items())))
    compiled={key:blob for key,blob,_hit in results}
    if stats is not None:
        hits=sum(hit for _key,_blob,hit in results)
        stats.update(shader_cache_hits=hits,shader_dxil_compiles=len(results)-hits,
                     unique_shader_sources=len(results))
    shaders=[nwp.ShaderRecord(i,s.entry_point,s.target,compiled[key],root_ids[i],s.family,*s.thread_group)
             for i,(s,key) in enumerate(zip(generated,keys,strict=True),1)]
    cap=nwp.CapabilityRecord(**nwp.derive_capability_requirements(resources,init,frame,shaders,roots),
                toolchain_dxc_version=version,toolchain_identity="dxc:"+version,
                compiler_fingerprint="sha256:v1:"+sha256(nwp.canonical_json_bytes(fingerprint)).hexdigest(),
                emitted_shader_targets=tuple(sorted({s.target for s in generated})),
                required_init_instructions=tuple(sorted({op.opcode for op in init})),
                required_frame_instructions=tuple(sorted({op.opcode for op in frame})))
    cap=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint())
    release=pin in version
    flags=nwp.linked_film_flags(parameters, mixed_glare=isinstance(selected,tuple) and film.glare is not None)
    model=nwp.NwpPackage(cap,resources,init,frame,parameters,shaders,roots,
                         audio_song=film.score,flags=(1 if release else 0)|flags)
    encoded=nwp.encode_package(model)
    nwp.decode_package(encoded,allow_dev=not release)
    if promoted and version==measured.REFERENCE_DXC:
        measured.verify_compiled(model)
        require(measured.digest(encoded)==measured.PROMOTED_NWP,
                "native UHD output differs from the exact qualified Windows production package")
    return encoded,len(unique),len(shaders),maximum


def export(document,output_directory,*,dxc=None,cache_dir=None,optimization="O2",
           allow_unpinned_dxc=False,byte_ceiling=None,observe_source=None,render_profile="1080p",
           generic_assets=False,validate_read=None):
    """Emit one native NWP and its resource build files through ordinary export."""
    started=time.perf_counter()
    require(isinstance(render_profile,str) and render_profile in RENDER_PROFILES,
            "select a supported whole-film render profile (1080p, 1440p, 2160p)")
    render_extent=RENDER_PROFILES[render_profile]
    import nw20_composition as composition
    from nw05_export import _publish_directory

    reference = not generic_assets and reference_delivery(document)
    target = "nw20.the_cube" if reference else Path(document.source_name).stem
    basename = "the_cube" if reference else "film"
    asset_name = "cube_assets" if reference else "film_assets"
    film=composition.read(document, observe_source=observe_source)
    if validate_read is not None:
        validate_read(film)  # Validation only; never replace the actual admitted Film.
    atlas=overlay_atlas(film,render_extent)
    out=Path(output_directory)
    require(not out.is_symlink() and not any(c in out.resolve().as_posix() for c in '"\r\n'),
            "unsupported Windows resource output path")
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".whole-film-",dir=out.parent) as tmp:
        stage=Path(tmp)/"artifact"
        stage.mkdir()
        scratch=Path(tmp)/"dxc"
        scratch.mkdir()
        stats={}
        data,unique,shader_count,shared=compile_whole(document,film,atlas,dxc=dxc,cache_dir=cache_dir,
                     optimization=optimization,allow_unpinned_dxc=allow_unpinned_dxc,stage=scratch,
                     render_extent=render_extent,stats=stats)
        require(byte_ceiling is None or len(data)<=byte_ceiling,
                f"whole-film package requires {len(data)} bytes (explicit ceiling {byte_ceiling})")
        score_sha=sha256(film.score).hexdigest()
        cue_rows=",\n".join(f"    {{100,{c.start},{c.end},{c.local_start},{json.dumps(c.label,ensure_ascii=True)}}}"
                           for c in film.clips)
        caption=wide_literal(film.credit or "")
        end_caption = (f"#define NW20_END_CAPTION_ROW {len(film.titles)-1}u\n"
                       if reference and film.credit is None and film.titles and film.titles[-1].text is not None else "")
        native_extent = (f"#define NW21_RENDER_WIDTH {render_extent[0]}u\n"
                         f"#define NW21_RENDER_HEIGHT {render_extent[1]}u\n"
                         if render_profile!="1080p" else "")
        header=f'''#pragma once
{native_extent}{end_caption}struct Cue {{ int resource; unsigned begin,end,local_begin; const char* name; }};
constexpr Cue cues[] = {{
{cue_rows}
}};
constexpr unsigned scoreEnd={film.score_end};
constexpr unsigned presentationEnd={film.end};
constexpr unsigned titleCount={len(film.titles)};
constexpr unsigned titleAtlasResource={ATLAS};
constexpr char scoreSha256[]="{score_sha}";
constexpr wchar_t credit[]={caption};
'''
        # Film package SHA and window title are compile-time linker inputs:
        # runtime also decodes and cross-checks the actual RCDATA schedule/score.
        if not reference:
            header += (f"constexpr wchar_t filmWindowTitle[]={wide_literal(target)};\n"
                       f'constexpr char filmPackageSha256[]="{sha256(data).hexdigest()}";\n')
        (stage/(basename+".nwp")).write_bytes(data)
        (stage/(asset_name+".h")).write_text(header,encoding="ascii",newline="\n")
        receipt={
            "format":"nwgraph.film-composition-export","version":1,"ok":True,"success":True,
            "delivery_state":"whole-film-package","target":target,"source":Path(document.source_name).name,
            "semantic_digest":film.digest,"package_bytes":len(data),"package_sha256":sha256(data).hexdigest(),
            "render_profile":render_profile,"render_extent":list(render_extent),
            "render_output_bytes":16*render_extent[0]*render_extent[1],
            "executable_bytes":0,"clip_count":len(film.clips),"title_count":len(film.titles),
            "score_sha256":score_sha,"score_end":film.score_end,"presentation_end":film.end,
            "silent_frames":film.end-film.score_end,"title_sha256":sha256(atlas).hexdigest(),
            "coda_title":film.credit,"standalone_cue_builds":0,"native_packages":1,
            "mirrored_titles":[{"text":t.text,"begin":t.start,"end":t.end,"reference":t.asset["id"]}
                               for t in film.titles if t.text is not None],
            "shared_prepared_bytes":shared,"shader_specializations":shader_count,"unique_shader_sources":unique,
            "clips":[{"label":c.label,"begin":c.start,"end":c.end,"local_begin":c.local_start,
                      "source_sha256":c.sources} for c in film.clips],
        }
        receipt["package_file"] = basename+".nwp"
        if not reference:
            receipt["window_title"] = target
        (stage/"composition.json").write_text(json.dumps(receipt,indent=2,sort_keys=True)+"\n",
                                              encoding="utf-8",newline="\n")
        (stage/(asset_name+".rc")).write_text(
            '#pragma code_page(65001)\n'+f'100 RCDATA "{(out/(basename+".nwp")).resolve().as_posix()}"\n',
            encoding="utf-8",newline="\n")
        stats.update(render_profile=render_profile,export_seconds=round(time.perf_counter()-started,6))
        (stage/("cube_profile_stats.json" if reference else "film_profile_stats.json")).write_text(json.dumps(stats,indent=2,sort_keys=True)+"\n",
                                                   encoding="utf-8",newline="\n")
        _publish_directory(stage,out)
        return receipt
