"""Read the editable film graph into one compiler IR; never build a scene target.

The global cut clock, title intervals and score are graph inputs. A separate
silent coda is optional for historical compositions. Sibling scene graphs or legacy recipes supply geometry and animation data, not
prebuilt packages, executables, or scene-local music. Rendering and packaging
belong to nw20_whole_film, after the complete program has been read.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from hashlib import sha256
import math
import os
from pathlib import Path
import re
import stat
from film_glare_wire import Glare, parse as parse_glare
import zlib

import audio_song
import audio_trajectory
import nw03_compiler as compiler
import nwp_package as nwp
import nw13_audio
import nw13_film
from nw20_film_assembly import _json

GRAPH = "productions/nw20/the_cube.nwgraph"
PREFIX = "nw.film."
RATE = 48000
CANVAS = (1920, 1080)
END_MAX = 0xFFFFFFFE
ID = re.compile(r"[a-z][a-z0-9_]{0,63}")
PORTABLE_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}(?:[-.][a-z0-9_]+)*")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def is_composition(document):
    return any(node.operator_id.startswith(PREFIX) for node in document.nodes.values())


def _require_root_contract(root):
    # Direct edited documents and metadata callers need the same boundary as
    # the parser, before opening or preparing any referenced source.
    require(root.version in compiler.FILM_COMPOSE_VERSIONS,
            f"unknown composition root version '{root.version}'")
    errors = compiler._validate_film_composition_params(root)
    if errors:
        raise ValueError(errors[0]["message"])


def authored_duration(document, *, primary=False):
    """Read the UI timeline extent without opening referenced assets."""
    roots = [node for node in document.ordered_nodes() if node.operator_id == PREFIX+"compose"]
    if len(roots) != 1:
        return None
    root = roots[0]
    try:
        _require_root_contract(root)
        node = document.nodes[root.inputs["clips"][0]]
        coda = document.nodes[root.inputs["coda"][0]] if "coda" in root.inputs else None
        end = int(_param(coda, "duration", 2*RATE)) if coda and not primary else 0
        seen = set()
        while node.node_id not in seen:
            seen.add(node.node_id)
            if node.operator_id == PREFIX+"clip_begin":
                return end if end <= END_MAX else None
            if node.operator_id != PREFIX+"clip":
                return None
            end += int(_param(node,"duration"))
            node = document.nodes[node.inputs["previous"][0]]
    except (KeyError, ValueError, TypeError):
        pass
    return None


def release_sample_end(document):
    """Strict connected clip extent for SDK-free release preflight."""
    roots=[n for n in document.nodes.values() if n.operator_id==PREFIX+"compose"]
    require(len(roots)==1,"release sample requires one composition")
    root=roots[0]
    _require_root_contract(root)
    require("coda" not in root.inputs,"release sample cannot have a silent coda")
    require(document.profile_id==nwp.COMMON_PROFILE_ID
            and document.requirements_digest==nwp.COMMON_REQUIREMENTS_DIGEST,
            "release sample requires Common")
    def source(node, port, kind=None):
        name,output=node.inputs[port]
        result=document.nodes[name]
        require(output=="out" and (kind is None or result.operator_id==PREFIX+kind),
                "invalid connected release sample input")
        return result
    clock=source(root,"clock","clock")
    require(tuple(int(_param(clock,k,d)) for k,d in
                  zip(("rate","width","height"),(RATE,*CANVAS),strict=True))==(RATE,*CANVAS),
            "release sample requires 48 kHz and Full HD")
    source(root,"score","score")
    node=source(root,"clips");seen=set();end=0
    while node.operator_id==PREFIX+"clip":
        require(node.node_id not in seen,"cyclic release sample clip lane")
        seen.add(node.node_id)
        length=int(_param(node,"duration"))
        require(length>0 and end+length<=END_MAX,"invalid release sample clip duration")
        end+=length
        node=source(node,"previous")
    require(node.operator_id==PREFIX+"clip_begin" and end>0
            and seen=={n.node_id for n in document.nodes.values() if n.operator_id==PREFIX+"clip"},
            "invalid or disconnected release sample clip lane")
    return end


def _param(node, name, default=None):
    values = node.params.get(name, ())
    if not values and default is not None:
        return default
    if name in {"text", "label", "production", "source", "layer", "sha256"} and values:
        return " ".join(values)
    require(len(values) == 1, f"{node.node_id}: missing or repeated {name}")
    return values[0]


_FX9_PROBE_BYTES = 64
_FX9_HEADER = "nwfx9-depth-study"
_FX9_OPERATOR_PREFIX = "nw.study.fx9."
_FX9_SCOPE = "nw413.candytron.fx9.depth-study"


class _Fx9LinkedRefusal(ValueError):
    """Private family is authoring-only, with an optional bounded raw receipt."""

    def __init__(self, *, probe=None, capture=None):
        super().__init__("FX9 depth study is authoring-only; linked film lowering is not supported")
        self.probe = probe
        self.capture = capture


def _refuse_fx9_linked(source, *, capture=None):
    """Only a negative classification, from the exact selected header bytes.

    Do not strip or encode all of a successful ordinary source. The optional
    BOM/ASCII whitespace probe identifies malformed private headers too,
    without treating them as a valid form or scanning their body.
    """
    binary = type(source) is bytes
    require(binary or type(source) is str, "linked source must be immutable bytes or text")
    bom = b"\xef\xbb\xbf" if binary else "\ufeff"
    space = b" \t\n\r\v\f" if binary else " \t\n\r\v\f"
    tag = _FX9_HEADER.encode("ascii") if binary else _FX9_HEADER
    at, limit = 0, min(len(source), _FX9_PROBE_BYTES)
    while at < limit and source[at] in space:
        at += 1
    if source.startswith(bom, at, limit):
        at += len(bom)
        if not binary:
            limit = min(limit, _FX9_PROBE_BYTES - 2)  # UTF-8 BOM has three bytes
        while at < limit and source[at] in space:
            at += 1
    if source.startswith(tag, at, limit):
        # Raw stream probes already have an exact byte boundary. For caller
        # text, only encode the recognized prefix (ASCII plus optional BOM).
        probe = source[:limit] if binary else source[:at+len(tag)].encode("utf-8")
        raise _Fx9LinkedRefusal(probe=probe, capture=capture)


def _refuse_fx9_materialized(document):
    """A typed object cannot be made ordinary by changing a name or digest."""
    if document is None:
        return
    source = getattr(document, "source_text", None)
    if source is not None:
        _refuse_fx9_linked(source)
    if getattr(document, "scope", None) == _FX9_SCOPE or any(
            node.operator_id.startswith(_FX9_OPERATOR_PREFIX)
            for node in getattr(document, "nodes", {}).values()):
        raise _Fx9LinkedRefusal()


def _capture_stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _open_linked_fd(path, flags):
    return os.open(path, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))


def _capture_linked(path, name, *, _catalog_budget=None, _catalog_score=False):
    """One regular held file; early veto or the one immutable ordinary read."""
    expected = path.stat(follow_symlinks=False)
    require(stat.S_ISREG(expected.st_mode), f"missing or linked composition source: {name}")
    with open(path, "rb", buffering=0, opener=_open_linked_fd) as stream:
        opened = os.fstat(stream.fileno())
        stamp = _capture_stamp(opened)
        require(stamp == _capture_stamp(expected), f"changed composition source owner: {name}")
        if _catalog_score:
            data = _catalog_budget.read_score(stream, opened.st_size)
            require(stream.tell() == len(data) == opened.st_size
                    and _capture_stamp(os.fstat(stream.fileno())) == stamp,
                    f"unstable composition score capture: {name}")
            return data
        probe_size = min(_FX9_PROBE_BYTES, opened.st_size)
        prefix = bytearray()
        # Raw FileIO can return fewer requested bytes before EOF. An incomplete
        # prefix is never authority for a whole ordinary-source read.
        while len(prefix) < probe_size:
            chunk = stream.read(probe_size - len(prefix))
            require(chunk, f"incomplete composition source prefix: {name}")
            prefix.extend(chunk)
        probe = bytes(prefix)
        _refuse_fx9_linked(probe, capture=stamp)
        # Rewind this same handle, not the pathname. No prefix+body full
        # concatenation or second immutable body. Recheck the actual bytes
        # which will reach both the catalog and the legacy compiler.
        stream.seek(0)
        data = (stream.read() if _catalog_budget is None
                else _catalog_budget.read_graph(stream, opened.st_size))
        require(stream.tell() == len(data) == opened.st_size and data.startswith(probe)
                and _capture_stamp(os.fstat(stream.fileno())) == stamp,
                f"unstable composition source capture: {name}")
        _refuse_fx9_linked(data, capture=stamp)
        return data


def _require_peer_name(name, suffix):
    require(type(name) is str and name.endswith(suffix) and len(name) <= 112 and PORTABLE_NAME.fullmatch(name)
            and name.split(".")[0] not in {"con", "prn", "aux", "nul",
            *(f"com{i}" for i in range(1,10)), *(f"lpt{i}" for i in range(1,10))},
            f"unsafe composition source name: {name}")


def _file(folder, name, suffix, *, max_bytes=None, _probe_linked=False, _catalog_budget=None):
    # Asset links are ordinary relative peer paths in a source project. Never
    # follow a junction/symlink or interpret a runtime path from JSON metadata.
    _require_peer_name(name, suffix)
    path = folder / name
    require(path.is_file() and not path.is_symlink() and path.resolve().parent == folder,
            f"missing or linked composition source: {name}")
    if _probe_linked:
        require(max_bytes is None and suffix in (".nwgraph", ".production.json"),
                "unexpected linked capture route")
        if _catalog_budget is not None:
            return _capture_linked(path, name, _catalog_budget=_catalog_budget)
        return _capture_linked(path, name)
    if _catalog_budget is not None:
        require(suffix == ".song.json" and max_bytes == 64 * 1024,
                "unexpected CAT score capture route")
        return _capture_linked(path, name, _catalog_budget=_catalog_budget, _catalog_score=True)
    if max_bytes is None:
        return path.read_bytes()
    require(path.stat().st_size <= max_bytes, f"oversized composition source: {name}")
    with path.open("rb") as stream:
        data = stream.read(max_bytes + 1)
    require(len(data) <= max_bytes, f"oversized composition source: {name}")
    return data


def _source_folder(document):
    require(not document.source_name.startswith("<"), "save composition in its source project before export")
    return Path(document.source_name).absolute().parent.resolve(strict=True)


@dataclass(frozen=True)
class SourceDependency:
    name: str
    suffix: str
    size: int
    sha256: str


def sources_match(document, dependencies):
    """Check prior reads against the same source confinement and exact bytes.

    Only previously consumed peers are needed: a new dependency can be
    selected only by changing the graph or one of its already tracked inputs.
    """
    try:
        folder = _source_folder(document)
        for dependency in dependencies:
            data = _file(folder, dependency.name, dependency.suffix,
                         max_bytes=dependency.size)
            if len(data) != dependency.size or sha256(data).hexdigest() != dependency.sha256:
                return False
    except (OSError, ValueError):
        return False
    return True


def _linked_graph(read_peer, name, width, height):
    """Admit one saved, self-contained Studio film. Never import/follow its peers."""
    data = read_peer(name, ".nwgraph")
    _refuse_fx9_linked(data)
    try:
        text = data.decode("utf-8")
        child, diagnostics = compiler.parse_graph_text(text, source_name=name)
        if child is None or diagnostics:
            reason = diagnostics[0]["message"] if diagnostics else "invalid document"
            raise ValueError(reason)
        duration, _ = _admit_linked_graph(child, width, height)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError(f"invalid linked film graph {name}: {exc}") from exc
    return name, text, duration, {"graph": sha256(data).hexdigest()}


def _admit_linked_graph(child, width, height, *, catalog=False):
    import nw06_frame_color_source
    nw06_frame_color_source.refuse_consumer(child, ValueError)
    # Compositions are not leaf clips. In particular a self or mutual
    # composition link is rejected before resolving another filename.
    if is_composition(child):
        raise ValueError("nested film compositions are not supported as clips")
    presents = [n for n in child.nodes.values() if n.operator_id == "nw.render.present"]
    if len(presents) != 1:
        raise ValueError("expected one Present output")
    present = presents[0]
    render = child.nodes[present.inputs["image"][0]]
    import nw06_export
    if render.operator_id in nw06_export.RENDER_OPERATORS:
        # This is the same closed, stateless typed leaf admitted by
        # ordinary NW06 export. It has no peer reader or child player.
        if catalog and any(n.operator_key == "nw.render.raster_passes@11.0.0" for n in child.nodes.values()):
            from nw06_raster_hierarchy_scene import read_scene
            scene = read_scene(child, _catalog_once=True)
        else:
            scene = nw06_export.raster_backend(child).read(child)
        require((scene.width, scene.height) == (width, height),
                "raster clip must use the composition's authored canvas")
        return scene.duration, scene
    if render.operator_id != "nw.render.film":
        raise ValueError("Present must be fed by a stateless film render")
    root = child.nodes[render.inputs["shader"][0]]
    if root.operator_id != nw13_film.OPERATOR:
        raise ValueError("expected a film shader on the presented path")
    if catalog:
        inputs=nw13_film.section_scene_inputs(child,root,_catalog_preflight=True)
        admitted=nw13_film._admit_film_inputs(child,root,inputs,portable_scene=True)
    else:
        admitted=nw13_film.admit_film(child,root)
    film, dispatch, _ = admitted
    _, recipes, _, scene, _, emitter = film
    if set(child.nodes) != {present.node_id, render.node_id, root.node_id, *recipes}:
        raise ValueError("clip has nodes outside the presented film and its geometry")
    if dispatch.profile != "production-v1" or dispatch.extent != (width, height):
        raise ValueError("clip must use production-v1 at the composition's authored canvas")
    if emitter is not None:
        raise ValueError("particle history is not supported in composition clips")
    return scene.duration_ticks, admitted



def _source_graph(read_peer, name, width, height):
    if name.endswith(".nwgraph"):
        return _linked_graph(read_peer, name, width, height)
    original = read_peer(name, ".production.json")
    _refuse_fx9_linked(original)
    spec = _json(original)
    if nw13_film.film_quad_fracture.KEY in spec:
        spec = nw13_film.parse_production(original.decode("utf-8"))
    else:
        spec = nw13_film.film_projected_surface.authored_production(original,spec)
    stem = name.removesuffix(".production.json")
    identifier = spec.get("id", "")
    require(spec.get("format") == "nw13.production" and spec.get("version") == 1
            and re.fullmatch(r"[a-z][a-z0-9_]{0,31}\." + re.escape(stem), identifier),
            f"invalid production identity: {name}")
    filenames = {kind: stem + "." + kind + ".json" for kind in ("scene", "geometry", "song")}
    graph_name = spec.get("graph", "")
    paths = {kind: Path(spec.get(kind, "")) for kind in filenames}
    require(Path(graph_name).name == stem + ".nwgraph"
            and all(path.name == filenames[kind] and path.parent == Path(graph_name).parent
                    for kind, path in paths.items()), f"unexpected production peer asset binding: {name}")
    rendering = spec.get("rendering", {})
    require((rendering.get("width"), rendering.get("height")) == (width, height),
            f"subgraph canvas differs from composition clock: {name}")
    geometry, scene = (read_peer(filenames[k], "." + k + ".json") for k in ("geometry", "scene"))
    # Do not import clip-local audio. The composition's score alone owns sound.
    text = nw13_film.import_graph(_json(geometry), _json(scene), spec, source_name=graph_name)
    _refuse_fx9_linked(text)
    document, diagnostics = compiler.parse_graph_text(text, source_name=graph_name)
    require(document is not None and not diagnostics, f"invalid clip graph: {name}")
    roots = compiler._reachable_shader_roots(document)
    require(len(roots) == 1 and roots[0].operator_id == nw13_film.OPERATOR,
            f"expected one film root in {name}")
    _, _, _, scene_doc, _, _ = nw13_film.read_film(document, roots[0])
    hashes = dict(zip(("production", "geometry", "scene"),
                      (sha256(raw).hexdigest() for raw in (original, geometry, scene)), strict=True))
    return identifier, text, scene_doc.duration_ticks, hashes


@dataclass(frozen=True)
class Clip:
    node: str
    label: str
    target: str
    start: int
    end: int
    local_start: int
    graph: str
    sources: dict[str, str]


@dataclass(frozen=True)
class Title:
    node: str
    start: int
    end: int
    fade_in: float
    fade_out: float
    asset: dict
    text: str | None = None
    glyphs: dict | None = None


@dataclass(frozen=True)
class Composition:
    digest: str
    rate: int
    width: int
    height: int
    clips: tuple[Clip, ...]
    titles: tuple[Title, ...]
    score: bytes
    score_end: int
    end: int
    credit: str | None
    glare: Glare | None = None


def read(document, *, observe_source=None, observe_budget=None):
    return _read(document, observe_source=observe_source, observe_budget=observe_budget)


def _read(document, *, observe_source=None, observe_budget=None, _catalog=None):
    _refuse_fx9_materialized(document)
    roots = [node for node in document.ordered_nodes() if node.operator_id == PREFIX+"compose"]
    require(len(roots) == 1 and all(node.operator_id.startswith(PREFIX) for node in document.nodes.values()),
            "composition requires exactly one root and only typed film composition nodes")
    _require_root_contract(roots[0])
    require(document.profile_id == nwp.COMMON_PROFILE_ID
            and document.requirements_digest == nwp.COMMON_REQUIREMENTS_DIGEST,
            "composition currently lowers only to the Common film profile")
    folder = _source_folder(document)
    used = set()
    inspected_sources = {}

    def inspect_peer(name, suffix):
        key = name, suffix
        require(key in inspected_sources, "source catalog requested a peer outside the captured roster")
        return inspected_sources[key]

    def read_peer(name, suffix, *, max_bytes=None):
        key = name, suffix
        data = (inspected_sources[key] if key in inspected_sources
                else _file(folder, name, suffix, max_bytes=max_bytes))
        require(max_bytes is None or len(data) <= max_bytes, f"oversized composition source: {name}")
        if observe_source is not None:
            observe_source(SourceDependency(name, suffix, len(data), sha256(data).hexdigest()))
        return data

    def take(node, expected):
        expected_ids = (expected,) if isinstance(expected, str) else expected
        require(node.operator_id in {PREFIX + item for item in expected_ids} and node.node_id not in used,
                f"unexpected or reused composition input: {node.node_id}")
        used.add(node.node_id)
        return node

    def input_of(node, port):
        source, output = node.inputs[port]
        require(output == "out", f"{node.node_id}: expected composition 'out' port")
        return document.nodes[source]

    def lane(root, port, kind):
        current = input_of(root, port)
        nodes = []
        while current.operator_id != PREFIX+kind+"_begin":
            allowed = ("title", "title_mirror") if kind == "title" else kind
            nodes.append(take(current, allowed))
            current = input_of(current, "previous")
        take(current, kind+"_begin")
        return reversed(nodes)

    root = take(roots[0], "compose")
    clock = take(input_of(root, "clock"), "clock")
    rate, width, height = (int(_param(clock, k, d)) for k,d in zip(
        ("rate", "width", "height"), (RATE, *CANVAS), strict=True))
    require(rate == RATE and (width, height) == CANVAS,
            "composition requires Common 48 kHz and Full HD")
    clip_nodes = tuple(lane(root, "clips", "clip"))
    names = tuple(_param(node, "production") for node in clip_nodes)
    if _catalog is None:
        # Complete the raw negative preflight for every unique selected peer:
        # even A/B/A must not start the catalog on A until B is classified.
        for name in dict.fromkeys(names):
            suffix = ".nwgraph" if name.endswith(".nwgraph") else ".production.json"
            inspected_sources[name, suffix] = _file(folder, name, suffix, _probe_linked=True)
        glare = parse_glare(_param(root, "glare")) if "glare" in root.params else None
        # This boundary precedes _source_graph -> _linked_graph -> raster.read,
        # which can already refine meshes during ordinary composition admission.
        # The scan never calls a raster reader, imports a production scene or emits
        # HLSL. Non-RPT7 catalogs receive no new source quota.
        from nw06_raster_hierarchy_catalog import scan_sources
        source_plan = scan_sources(names, inspect_peer, (width, height), glare=glare)
    else:
        recognition = _catalog
        require(recognition.names == names and "glare" not in root.params, "CAT captured roster changed")
        glare = None
        captured = {peer.name: peer for peer in recognition.peers}
        source_plan = None  # the option's rolling plan is authorized before lowering
    if source_plan is not None and observe_budget is not None:
        observe_budget(source_plan.receipt())
    clips, cursor, subgraphs = [], 0, {}
    labels = set()
    for node, name in zip(clip_nodes, names, strict=True):
        require(_param(node, "production") == name, "composition source changed after raw preflight")
        label = _param(node, "label")
        require(label not in labels and 1 <= len(label) <= 96 and label.isascii()
                and all(0x20 <= ord(c) <= 0x7E for c in label), f"invalid or repeated clip label: {label}")
        labels.add(label)
        if name not in subgraphs:
            if _catalog is None:
                subgraphs[name] = _source_graph(read_peer, name, width, height)
            else:
                peer = captured[name]
                # This private layout carries authored cuts, not admitted
                # child duration. The active bank verifies every own cut
                # against the one stock semantic read before emission.
                subgraphs[name] = name, peer.graph.source_text, END_MAX, {"graph": peer.digest}
        target, text, source_end, hashes = subgraphs[name]
        length, offset = (int(_param(node,k)) for k in ("duration","local_start"))
        require(0 <= offset < offset+length <= source_end and cursor+length <= END_MAX,
                f"{node.node_id}: clip window exceeds its subgraph or the sample clock")
        end = cursor + length
        clips.append(Clip(node.node_id,label,target,cursor,end,offset,text,hashes))
        cursor = end
    require(bool(clips), "composition needs at least one primary clip")
    titles, entries = [], {}
    for node in lane(root, "titles", "title"):
        if node.operator_id == PREFIX + "title_mirror":
            require(titles and titles[-1].text is None,
                    f"{node.node_id}: mirrored caption must follow an ordinary title")
            previous = titles[-1]
            glyphs = _json(read_peer(_param(node, "source"), ".json"))
            text = _param(node, "text")
            require(glyphs.get("reference_layer") == previous.asset["id"],
                    f"{node.node_id}: caption glyphs do not match the previous title style")
            titles.append(Title(node.node_id, previous.start, previous.end, previous.fade_in,
                                previous.fade_out, previous.asset, text, glyphs))
            continue
        source, layer = (_param(node,k) for k in ("source","layer"))
        require(ID.fullmatch(layer) is not None, f"{node.node_id}: invalid title asset ID")
        if source not in entries:
            raw = _json(read_peer(source, ".json"))
            found = {item["id"]:item for item in raw["layers"]}
            require(len(found) == len(raw["layers"]), f"{source}: duplicate title layer")
            entries[source] = found
        require(layer in entries[source], f"{node.node_id}: unseen title layer {layer}")
        start, end = (int(_param(node,k)) for k in ("begin","end"))
        fi, fo = (float(_param(node,k,d)) for k,d in (("fade_in",.1),("fade_out",.9)))
        require(0 <= start < end <= cursor and 0 <= fi <= fo <= 1,
                f"{node.node_id}: title interval or fade is out of range")
        titles.append(Title(node.node_id,start,end,fi,fo,entries[source][layer]))
    audio = take(input_of(root, "score"), "score")
    song = (_json(read_peer(_param(audio, "source"), ".song.json"))
            if _catalog is None else recognition._score_document)
    require(song.get("tick_rate_hz") == rate and song.get("duration_ticks") == cursor,
            "score duration must match the final visual cut exactly")
    if song.get("format") == audio_trajectory.MANIFEST:
        score = audio_trajectory.compile_authored(
            song, lambda name, limit: _json(read_peer(name, ".json", max_bytes=limit)))
    else:
        score = nw13_audio.compile_to_nwas(song, max_encoded_bytes=nwp.MAX_SECTION_BYTES)
    require(sha256(score).hexdigest() == _param(audio, "sha256")
            and audio_song.decode_song(score)["duration_ticks"] == cursor,
            "procedural score fails the authored content identity")
    end, credit = cursor, None
    if "coda" in root.inputs:
        coda = take(input_of(root, "coda"), "coda")
        end += int(_param(coda, "duration", 2*RATE))
        credit = _param(coda, "text")
        require(cursor < end <= END_MAX and 1 <= len(credit) <= 160 and credit.isprintable(),
                "invalid silent coda duration or text")
    if glare is not None:
        require(glare.active_in(0,cursor),"glare must intersect the primary linked film")
    require(len(used) == len(document.nodes), "composition contains disconnected nodes")
    return Composition(document.semantic_digest(),rate,width,height,tuple(clips),tuple(titles),score,cursor,end,credit,glare)


def _decode_mask(layer, *, max_width=2048, max_height=1024):
    w, h = layer["extent"]
    require(type(w) is int and type(h) is int and 0 < w <= max_width and 0 < h <= max_height,
            "invalid title intensity-map dimensions")
    decoder = zlib.decompressobj()
    data = decoder.decompress(base64.b64decode(layer["mask"], validate=True), w*h+1)
    require(len(data) == w*h and decoder.eof and not decoder.unused_data, "invalid title intensity map")
    return w, h, data


def _placement(layer, w, h, canvas=CANVAS):
    cw, ch = canvas
    scale = min(ch/h, cw/w)
    center, size = layer["center"], layer["size"]
    require(len(center) == len(size) == 2 and all(math.isfinite(x) for x in [*center, *size])
            and all(0 < x <= 4 for x in size), "invalid title layout")
    dx, dy = (s*k*scale for s, k in zip(size, (w,h), strict=True))
    return center[0]*cw, center[1]*ch-dy/2, dx, dy


def _rasterize(data, w, h, left, top, dx, dy, *, canvas=CANVAS):
    cw, ch = canvas
    x0,y0=math.ceil(left-.5),math.ceil(top-.5)
    width,height=math.ceil(left+dx-.5)-x0,math.ceil(top+dy-.5)-y0
    require(0<=x0<x0+width<=cw and 0<=y0<y0+height<=ch,"title lies outside the authored canvas")
    def taps(i,offset,span,n):
        v=max(0.,min(n-1,(i+.5-offset)*n/span-.5))
        lo=math.floor(v)
        return lo,min(n-1,lo+1),v-lo
    xs=[taps(x,left,dx,w) for x in range(x0,x0+width)]
    mask=bytearray()
    for y in range(y0,y0+height):
        a,b,v=taps(y,top,dy,h)
        for i,j,u in xs:
            p=data[a*w+i]*(1-u)+data[a*w+j]*u
            q=data[b*w+i]*(1-u)+data[b*w+j]*u
            mask.append(round(p*(1-v)+q*v))
    return (x0,y0,width,height),mask


def title_pixels(layer, canvas=CANVAS):
    w, h, data = _decode_mask(layer)
    return _rasterize(data, w, h, *_placement(layer, w, h, canvas), canvas=canvas)


def ink_bounds(rect, mask):
    """Half-open visible mask bounds (including antialiased edge pixels)."""
    x, y, w, h = rect
    left, top, right, bottom = w, h, 0, 0
    for i, alpha in enumerate(mask):
        if alpha:
            yy, xx = divmod(i, w)
            left, top = min(left, xx), min(top, yy)
            right, bottom = max(right, xx+1), max(bottom, yy+1)
    require(left < right and top < bottom, "empty title artwork")
    return x+left, y+top, x+right, y+bottom


def title_output_pixels(title, canvas=CANVAS):
    if title.text is None:
        return title_pixels(title.asset, canvas)
    atlas = title.glyphs
    refw, refh, reference = _decode_mask(title.asset)
    require(isinstance(atlas, dict) and atlas.get("format") == "nw20.outro-glyphs"
            and atlas.get("version") == 1 and atlas.get("reference_layer") == title.asset["id"]
            and sha256(reference).hexdigest() == atlas.get("reference_mask_sha256"),
            "mirrored title glyphs must be bound to the exact original bitmap")
    tracking, space = (atlas["tracking"], atlas["space"])
    require(type(tracking) is int and 0 <= tracking <= 64 and type(space) is int and 0 < space <= 128,
            "invalid mirrored-title glyph spacing")
    letters = atlas["glyphs"]
    require(isinstance(letters, dict) and 1 <= len(letters) <= 94
            and 1 <= len(title.text) <= 160 and title.text == title.text.strip()
            and all(c == " " or c in letters and c.isascii() and c.isprintable() for c in title.text),
            "mirrored caption contains a character unavailable in its authored glyph art")
    loaded = {c:_decode_mask(letters[c], max_width=256, max_height=refh)
              for c in set(title.text) - {" "}}
    require(all(glyph[1] == refh for glyph in loaded.values()), "mirrored glyphs must share the source baseline")
    left, top, dx, dy = _placement(title.asset, refw, refh, canvas)
    pixels_per_texel = dx/refw
    columns = sum(space if c == " " else loaded[c][0] for c in title.text)+tracking*(len(title.text)-1)
    require(0 < columns <= canvas[0]/pixels_per_texel,
            "mirrored caption exceeds the authored canvas")
    strip = bytearray(columns*refh)
    at = 0
    for c in title.text:
        if c == " ":
            at += space+tracking
            continue
        w, _, values = loaded[c]
        for row in range(refh):
            strip[row*columns+at:row*columns+at+w] = values[row*w:(row+1)*w]
        at += w+tracking
    # Evaluate both on their original vertical/pixel phase. Translate the new
    # mask an integer number of pixels so the *visible* margins, not transparent
    # texture padding, match. The white blend/fade is identical for both rows.
    rect, mask = _rasterize(strip, columns, refh, left % 1, top, columns*pixels_per_texel, dy,
                            canvas=canvas)
    x0, y0, w, h = rect
    old_rect, old_mask = title_pixels(title.asset, canvas)
    old_left, _, old_right, _ = ink_bounds(old_rect, old_mask)
    new_left, _, new_right, _ = ink_bounds(rect, mask)
    offset = canvas[0] - old_left - new_right
    require(old_right <= new_left+offset and 0 <= x0+offset and x0+offset+w <= canvas[0],
            "mirrored caption overlaps the original title or leaves the canvas")
    return (x0+offset, y0, w, h),mask
