"""Read the editable film graph into one compiler IR; never build a scene target.

The global cut clock, title intervals, score and separate silent coda are graph
inputs. Sibling recipes supply referenced geometry and animation data, not
prebuilt packages, executables, or scene-local music. Rendering and packaging
belong to nw20_whole_film, after the complete program has been read.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from hashlib import sha256
import math
from pathlib import Path
import re
import zlib

import audio_song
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


def authored_duration(document):
    """Read the UI timeline extent without opening referenced assets."""
    roots = [node for node in document.ordered_nodes() if node.operator_id == PREFIX+"compose"]
    if len(roots) != 1:
        return None
    root = roots[0]
    try:
        coda = document.nodes[root.inputs["coda"][0]]
        node = document.nodes[root.inputs["clips"][0]]
        end = int(_param(coda,"duration",2*RATE))
        for _ in range(101):
            if node.operator_id == PREFIX+"clip_begin":
                return end if end <= END_MAX else None
            if node.operator_id != PREFIX+"clip":
                return None
            end += int(_param(node,"duration"))
            node = document.nodes[node.inputs["previous"][0]]
    except (KeyError, ValueError, TypeError):
        pass
    return None


def _param(node, name, default=None):
    values = node.params.get(name, ())
    if not values and default is not None:
        return default
    if name in {"text", "label", "production", "source", "layer", "sha256"} and values:
        return " ".join(values)
    require(len(values) == 1, f"{node.node_id}: missing or repeated {name}")
    return values[0]


def _file(folder, name, suffix):
    # Asset links are ordinary relative peer paths in a source project. Never
    # follow a junction/symlink or interpret a runtime path from JSON metadata.
    require(name.endswith(suffix) and len(name) <= 112 and PORTABLE_NAME.fullmatch(name)
            and name.split(".")[0] not in {"con", "prn", "aux", "nul",
            *(f"com{i}" for i in range(1,10)), *(f"lpt{i}" for i in range(1,10))},
            f"unsafe composition source name: {name}")
    path = folder / name
    require(path.is_file() and not path.is_symlink() and path.resolve().parent == folder,
            f"missing or linked composition source: {name}")
    return path.read_bytes()


def _source_graph(folder, name, width, height):
    original = _file(folder, name, ".production.json")
    spec = _json(original)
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
    geometry, scene = (_file(folder, filenames[k], "." + k + ".json") for k in ("geometry", "scene"))
    # Do not import clip-local audio. The composition's score alone owns sound.
    text = nw13_film.import_graph(_json(geometry), _json(scene), spec, source_name=graph_name)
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
    credit: str


def read(document):
    roots = [node for node in document.ordered_nodes() if node.operator_id == PREFIX+"compose"]
    require(len(roots) == 1 and all(node.operator_id.startswith(PREFIX) for node in document.nodes.values()),
            "composition requires exactly one root and only typed film composition nodes")
    require(document.profile_id == nwp.COMMON_PROFILE_ID
            and document.requirements_digest == nwp.COMMON_REQUIREMENTS_DIGEST,
            "composition currently lowers only to the Common film profile")
    require(not document.source_name.startswith("<"), "save composition in its source project before export")
    folder = Path(document.source_name).absolute().parent.resolve(strict=True)
    used = set()

    def take(node, expected):
        require(node.operator_id == PREFIX+expected and node.node_id not in used,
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
            require(len(nodes)<100, f"too many {kind} nodes")
            nodes.append(take(current, kind))
            current = input_of(current, "previous")
        take(current, kind+"_begin")
        return reversed(nodes)

    root = take(roots[0], "compose")
    clock = take(input_of(root, "clock"), "clock")
    rate, width, height = (int(_param(clock, k, d)) for k,d in zip(
        ("rate", "width", "height"), (RATE, *CANVAS), strict=True))
    require(rate == RATE and (width, height) == CANVAS,
            "composition requires Common 48 kHz and Full HD")
    clips, cursor, subgraphs = [], 0, {}
    labels = set()
    for node in lane(root, "clips", "clip"):
        label, name = (_param(node,k) for k in ("label","production"))
        require(label not in labels and 1 <= len(label) <= 96 and label.isascii()
                and all(0x20 <= ord(c) <= 0x7E for c in label), f"invalid or repeated clip label: {label}")
        labels.add(label)
        if name not in subgraphs:
            subgraphs[name] = _source_graph(folder, name, width, height)
        target, text, source_end, hashes = subgraphs[name]
        length, offset = (int(_param(node,k)) for k in ("duration","local_start"))
        require(0 <= offset < offset+length <= source_end and cursor+length <= END_MAX,
                f"{node.node_id}: clip window exceeds its subgraph or the sample clock")
        end = cursor + length
        clips.append(Clip(node.node_id,label,target,cursor,end,offset,text,hashes))
        cursor = end
    require(1 <= len(clips) <= 100, "composition needs 1 to 100 primary clips")
    titles, entries = [], {}
    for node in lane(root, "titles", "title"):
        source, layer = (_param(node,k) for k in ("source","layer"))
        require(ID.fullmatch(layer) is not None, f"{node.node_id}: invalid title asset ID")
        if source not in entries:
            raw = _json(_file(folder, source, ".json"))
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
    song = _json(_file(folder, _param(audio, "source"), ".song.json"))
    require(song.get("tick_rate_hz") == rate and song.get("duration_ticks") == cursor,
            "score duration must match the final visual cut exactly")
    score = nw13_audio.compile_to_nwas(song)
    require(sha256(score).hexdigest() == _param(audio, "sha256")
            and audio_song.decode_song(score)["duration_ticks"] == cursor,
            "procedural score fails the authored content identity")
    coda = take(input_of(root, "coda"), "coda")
    require(len(used) == len(document.nodes), "composition contains disconnected nodes")
    end = cursor + int(_param(coda, "duration", 2*RATE))
    credit = _param(coda, "text")
    require(cursor < end <= END_MAX and 1 <= len(credit) <= 160 and credit.isprintable(),
            "invalid silent coda duration or text")
    return Composition(document.semantic_digest(),rate,width,height,tuple(clips),tuple(titles),score,cursor,end,credit)


def title_pixels(layer):
    w,h=layer["extent"]
    require(type(w) is int and type(h) is int and 0<w<=2048 and 0<h<=1024,
            "invalid title intensity-map dimensions")
    decoder=zlib.decompressobj()
    data=decoder.decompress(base64.b64decode(layer["mask"],validate=True),w*h+1)
    require(len(data)==w*h and decoder.eof and not decoder.unused_data,"invalid title intensity map")
    cw,ch=CANVAS
    scale=min(ch/h,cw/w)
    center,size=layer["center"],layer["size"]
    require(len(center)==len(size)==2 and all(math.isfinite(x) for x in [*center,*size])
            and all(0 < x <= 4 for x in size),"invalid title layout")
    dx,dy=(s*k*scale for s,k in zip(size,(w,h),strict=True))
    left=center[0]*cw
    top=center[1]*ch-dy/2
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
