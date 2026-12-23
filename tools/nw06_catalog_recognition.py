"""Private, non-default CAT recognition. A route is not semantic admission."""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json

import nw03_compiler as compiler
import nw20_composition as composition
import nwp_package as nwp

_KIB = 1024
_MIB = 1024 * _KIB
_BLOCK = 16 * _KIB
_RENDER = frozenset(f"{v}.0.0" for v in (1, 5, 6, 7, 8, 9, 10, 11))


@dataclass(frozen=True)
class _Limits:
    member: int = 2 * _MIB
    raw: int = 8 * _MIB
    line: int = 512 * _KIB
    lines: int = 32768
    nodes: int = 8192
    tokens: int = 4096
    kept: int = 256 * _MIB
    scratch: int = 64 * _MIB
    peer_arena: int = 32 * _MIB
    peer_scratch: int = 32 * _MIB


class _Budget:
    """Conservative logical backing; checks precede lexical/AST allocation."""

    def __init__(self, limits):
        self.limits = limits
        self.raw = self.kept = self.active = self.peak = 0

    def retain(self, size):
        if not 0 <= size <= self.limits.kept - self.kept:
            raise ValueError("CAT recognition retained parser budget")
        self.kept += size

    @contextmanager
    def temporary(self, size):
        if not 0 <= size <= self.limits.scratch - self.active:
            raise ValueError("CAT recognition live lexical scratch budget")
        self.active += size
        self.peak = max(self.peak, self.active)
        try:
            yield
        finally:
            self.active -= size

    def read_graph(self, stream, size):
        if not 0 <= size <= min(self.limits.member, self.limits.raw - self.raw):
            raise ValueError("CAT recognition raw peer budget")
        self.raw += size
        return self._read_immutable(stream, size, "peer")

    def read_score(self, stream, size):
        if not 0 <= size <= 64 * _KIB:
            raise ValueError("CAT recognition raw score budget")
        return self._read_immutable(stream, size, "score")

    def _read_immutable(self, stream, size, label):
        self.retain(size + 128)
        # The immutable retained body and mutable fill buffer are separate.
        with self.temporary(size + 4096):
            buf = bytearray(size)
            view = memoryview(buf)
            used = 0
            while used < size:
                n = stream.readinto(view[used:min(size, used + _BLOCK)])
                if not n:
                    raise ValueError(f"CAT recognition short {label} read")
                used += n
            if stream.read(1):
                raise ValueError(f"CAT recognition {label} grew during capture")
            return bytes(view)


class _ParserAccount:
    """One graph, with retained charges accumulating across its invocation."""

    def __init__(self, budget, source):
        if type(budget) is not _Budget or type(source) is not bytes:
            raise TypeError("CAT parser account needs an owned immutable capture")
        self.budget = budget
        self.source = source
        self.nodes = self.count = self.longest = self.arena = 0

    def _retain(self, size):
        if not 0 <= size <= self.budget.limits.peer_arena - self.arena:
            raise ValueError("CAT recognition per-peer parser arena limit")
        self.budget.retain(size)
        self.arena += size

    def _raw_lines(self):
        pos = count = 0
        while True:
            # Search only within the next permitted byte window, before UTF-8
            # decode, tokenization, or AST allocation. LF is unchanged in UTF-8.
            end = self.source.find(b"\n", pos, pos + self.budget.limits.line + 1)
            final = end == -1
            if final:
                end = len(self.source)
            span = end - pos
            count += 1
            if span > self.budget.limits.line or count > self.budget.limits.lines:
                raise ValueError("CAT recognition raw physical line byte budget")
            yield span
            if final:
                return
            pos = end + 1

    def decode(self):
        for span in self._raw_lines():
            self.count += 1
            self.longest = max(self.longest, span)
        self._retain(4 * len(self.source) + 1024)
        return self.source.decode("utf-8")

    def lines(self, text):
        pos = 0
        for raw_span in self._raw_lines():
            end = text.find("\n", pos)
            final = end == -1
            if final:
                end = len(text)
            span = end - pos
            # Persistent parser strings/records; raw source and scratch
            # are charged elsewhere. Formatting scratch covers both lexer
            # accumulators and the selected joins while this line is live:
            # ASCII list refs are cheap, non-ASCII costs at least two raw bytes.
            self._retain(4 * span + 512)
            scratch = 56 * raw_span + 4096
            if scratch > self.budget.limits.peer_scratch:
                raise ValueError("CAT recognition per-peer lexical scratch limit")
            with self.budget.temporary(scratch):
                yield text[pos:end]
            pos = end + 1

    def token(self, count):
        if count >= self.budget.limits.tokens:
            raise ValueError("CAT recognition token budget")

    def retain_tokens(self, tokens):
        # Parse diagnostics may interpolate identifiers/directives and
        # repr() parameter keys; never feed them an unbounded token or
        # an expanded spelling. Param values are opaque until semantics.
        keys = min(2, len(tokens)) if tokens and tokens[0] == "param" else len(tokens)
        if sum(4 * len(tokens[i]) + 128 for i in range(keys)) > 60 * _KIB:
            raise ValueError("CAT recognition identifier/diagnostic expansion budget")
        if any(len(tokens[i]) > 4096 for i in range(keys)):
            raise ValueError("CAT recognition identifier/diagnostic expansion budget")
        self._retain(144 * len(tokens))

    def node(self):
        if self.nodes >= self.budget.limits.nodes:
            raise ValueError("CAT recognition node budget")
        self.nodes += 1
        self._retain(2048)


    def check_topology(self, document):
        _check_topology(document)

    @contextmanager
    def structural_validation(self, document):
        # Reuse stock compact field/port/ownership checks, not the costly
        # materializing readers. Bound diagnostic and table backing before
        # entering that validator, including any finite clamp formatting.
        rows = fields = split_peak = 0
        for node in document.nodes.values():
            rules = compiler.parameter_rules(node)
            raster = compiler._raster_contract.is_raster_value(node)
            retained = node.operator_id in compiler._retained_contract.RETAINED_OPERATORS
            types = {}
            if raster:
                types = compiler._raster_contract.operator_spec(node)[3]
            elif retained:
                types = compiler._retained_contract.operator_specs(node.version).get(
                    node.operator_id, (None, None, None, {}))[3]
            rows += len(node.inputs) + len(node.params) + len(rules)
            for name, tokens in node.params.items():
                rule = rules.get(name)
                if (rule is not None and rule.get("kind") == "string") or types.get(name) == "string":
                    if raster:
                        # The stock flat raster-value reader may tokenize its
                        # opaque string for shape even though it keeps the
                        # original token. Scope that temporary split here.
                        split_peak = max(split_peak, 96 * sum(map(len, tokens)))
                    continue
                if (node.operator_id, name) == ("nw.shader.expr", "expression"):
                    continue
                fields += len(tokens)
                if sum(4 * len(t) + 32 for t in tokens) > 60 * _KIB:
                    raise ValueError("CAT recognition structural diagnostic input bound")

        if rows > 65536 or fields > 131072:
            raise ValueError("CAT recognition structural record bounds")
        live = 4096 + 512 * len(document.nodes) + 192 * rows + 32 * fields + split_peak
        if live > self.budget.limits.peer_scratch:
            raise ValueError("CAT recognition per-peer structural scratch limit")
        with self.budget.temporary(live):
            yield


@dataclass(frozen=True)
class _Peer:
    name: str
    source: bytes
    digest: str
    graph: compiler.GraphDocument
    kind: str
    lexical_shape: tuple[int, int, int]  # longest physical line, lines, node directives


@dataclass(frozen=True)
class _Recognition:
    route: str
    names: tuple[str, ...] = ()
    peers: tuple[_Peer, ...] = ()
    score: bytes | None = None
    raw_bytes: int = 0
    retained_bytes: int = 0
    lexical_peak: int = 0
    _score_document: dict | None = None


def _check_topology(child):
    # The stock semantic traversal recurses and clones path lists and
    # subparses opaque recipes. Recognition only needs finite structural
    # closure: every edge resolves and the typed Present chain is acyclic.
    # This still uses the stock parser's own graph records.
    visited = {}
    for node in child.nodes:
        if node in visited:
            continue
        visited[node] = 1
        stack = [(node, iter(child.nodes[node].inputs.values()))]
        while stack:
            name, edges = stack[-1]
            row = next(edges, None)
            if row is None:
                visited[name] = 2
                stack.pop()
                continue
            source, _ = row
            if source not in child.nodes:
                raise ValueError("CAT recognition unresolved graph edge")
            state = visited.get(source, 0)
            if state == 1:
                raise ValueError("CAT recognition cyclic source graph")
            if state == 0:
                visited[source] = 1
                stack.append((source, iter(child.nodes[source].inputs.values())))


def _peer_kind(child):
    if composition.is_composition(child):
        raise ValueError("CAT recognition rejects nested compositions")
    presents = [n for n in child.nodes.values() if n.operator_id == "nw.render.present"]
    if len(presents) != 1 or "image" not in presents[0].inputs:
        raise ValueError("CAT recognition requires one connected Present")
    render = child.nodes[presents[0].inputs["image"][0]]
    if any(n.operator_key == "nw.render.raster_passes@11.0.0" and n is not render
           for n in child.nodes.values()):
        raise ValueError("CAT recognition shadow Render11 outside selected Present")
    if render.operator_id == "nw.render.raster_passes" and render.version in _RENDER:
        return "raster" + render.version
    if render.operator_key == "nw.render.film@1.0.0" and "shader" in render.inputs:
        root = child.nodes[render.inputs["shader"][0]]
        if root.operator_key == "nw.shader.film@1.0.0":
            # This identifies a candidate, not stateless SDF semantic admission.
            return "sdf-candidate"
    return "legacy"


def _root_metadata(document):
    root = None
    for node in document.nodes.values():
        if node.operator_id == "nw.film.compose":
            if root is not None:
                raise ValueError("CAT recognition needs one composition root")
            root = node
    if root is None:
        return None
    composition._require_root_contract(root)

    def edge(key, allowed):
        clip, port = root.inputs[key]
        target = document.nodes.get(clip)
        if port != "out" or target is None or target.operator_id not in allowed:
            raise ValueError("CAT recognition invalid composer edge")
        return target

    clock = edge("clock", ("nw.film.clock",))
    edge("clips", ("nw.film.clip", "nw.film.clip_begin"))
    titles = edge("titles", ("nw.film.title", "nw.film.title_mirror", "nw.film.title_begin"))
    edge("score", ("nw.film.score",))
    if "coda" in root.inputs:
        edge("coda", ("nw.film.coda",))
    if (document.profile_id != nwp.COMMON_PROFILE_ID
            or document.requirements_digest != nwp.COMMON_REQUIREMENTS_DIGEST
            or "coda" in root.inputs or "glare" in root.params
            or titles.operator_id != "nw.film.title_begin"):
        return None
    if tuple(int(composition._param(clock, k, v)) for k, v in
             zip(("rate", "width", "height"), (48000, 1920, 1080), strict=True)) != (48000, 1920, 1080):
        return None
    return root



def _uses_legacy_manifest(document, root):
    """Recognize a positive stock manifest roster before CAT-only caps.

    The caller already owns stock parsed root records. Use a constant-space
    walk of their actual clip chain; never infer a route from a filename
    suffix outside a valid, connected clip occurrence.
    """
    def source(node, port, allowed):
        name, output = node.inputs[port]
        child = document.nodes.get(name)
        if output != "out" or child is None or child.operator_id not in allowed:
            raise ValueError("CAT recognition invalid composer edge")
        return child

    score=source(root,"score",("nw.film.score",))
    composition._require_peer_name(composition._param(score,"source"),".song.json")
    clip=source(root,"clips",("nw.film.clip","nw.film.clip_begin"))
    count=0
    manifest=False
    while clip.operator_id == "nw.film.clip":
        if count >= len(document.nodes):
            raise ValueError("CAT recognition cyclic clip roster")
        name=composition._param(clip,"production")
        if type(name) is str and name.endswith(".production.json"):
            composition._require_peer_name(name,".production.json")
            manifest=True
        else:
            composition._require_peer_name(name,".nwgraph")
        clip=source(clip,"previous",("nw.film.clip","nw.film.clip_begin"))
        count+=1
    # Connected root, clock, title_begin, score, clip_begin and each
    # terminated clip occurrence are distinct typed node roles.
    if not count or count + 5 != len(document.nodes):
        raise ValueError("CAT recognition disconnected composition root node")
    return manifest

def _root(document, root):
    used = {root.node_id}
    def previous(node, key, kind=None):
        target, output = node.inputs[key]
        peer = document.nodes[target]
        composition.require(output == "out" and (kind is None or peer.operator_id == kind),
                            "CAT recognition invalid composer edge")
        used.add(target)
        return peer
    previous(root, "clock", "nw.film.clock")
    previous(root, "titles", "nw.film.title_begin")
    node = previous(root, "clips")
    score = previous(root, "score", "nw.film.score")
    names = []
    visited = set()
    while node.operator_id == "nw.film.clip":
        if node.node_id in visited or len(names) >= 128:
            raise ValueError("CAT recognition clip chain budget")
        visited.add(node.node_id)
        names.append(composition._param(node, "production"))
        node = previous(node, "previous")
    if node.operator_id != "nw.film.clip_begin" or not names:
        raise ValueError("CAT recognition invalid clip chain")
    if used != document.nodes.keys():
        raise ValueError("CAT recognition disconnected composition root node")
    if not all(name.endswith(".nwgraph") for name in names):
        raise ValueError("CAT recognition clip roster changed after manifest selection")
    if len(set(names)) > 96:
        raise ValueError("CAT recognition distinct peer budget")
    return tuple(reversed(names)), composition._param(score, "source")


def _score_form(data):
    # Use the same byte encoding detection/decoding as the stock JSON byte
    # reader. Scan that text, not raw ASCII byte sentinels (UTF-16/32 escapes).
    text = data.decode(json.detect_encoding(data), "surrogatepass")
    depth = maximum = 0
    quoted = escaped = False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            maximum = max(maximum, depth)
            if depth > 64:
                raise ValueError("CAT recognition score depth budget")
        elif char in "]}":
            depth -= 1
            if depth < 0:
                raise ValueError("CAT recognition invalid score nesting")
    return composition._json(text), maximum


def _typed_score_limits(score, size, depth):
    instruments, tracks = score.get("instruments"), score.get("tracks")
    if (size > 16 * _KIB or depth > 16 or type(instruments) is not list
            or type(tracks) is not list or len(instruments) > 8 or len(tracks) > 8):
        raise ValueError("CAT typed score limits")
    notes = 0
    for track in tracks:
        if type(track) is not dict or type(track.get("notes")) is not list:
            raise ValueError("CAT typed score tracks")
        notes += len(track["notes"])
        if notes > 128:
            raise ValueError("CAT typed score note limit")


def _recognize(document, *, _limits=_Limits()):
    """Return a provisional route with one captured/parsed roster, never valid/ok.

    Intentionally called by private tests only until the ordinary consumer,
    separately qualified materialization and reciprocal file handbacks land.
    """
    composition._refuse_fx9_materialized(document)
    root = _root_metadata(document)
    if root is None or _uses_legacy_manifest(document, root):
        return _Recognition("stock-root")
    budget = _Budget(_limits)
    # The caller already owns this parsed root; bound every private copy
    # (including UTF-8 sizing) before walking its structures.
    text = document.source_text
    if len(text) > 128 * _KIB or len(document.nodes) > 512:
        raise ValueError("CAT recognition root budget")
    with budget.temporary(8192):
        root_size = 0
        for offset in range(0, len(text), 1024):
            root_size += len(text[offset:offset + 1024].encode("utf-8"))
            if root_size > 128 * _KIB:
                raise ValueError("CAT recognition root budget")
    budget.retain(4 * len(text) + 2048 * len(document.nodes))
    selected = _root(document, root)
    if selected is None:
        return _Recognition("stock-root")
    names, score_name = selected
    folder = composition._source_folder(document)
    captures = {}
    for name in dict.fromkeys(names):
        captures[name] = composition._file(
            folder, name, ".nwgraph", _probe_linked=True, _catalog_budget=budget)
    # Complete the raw guard on every distinct peer before the first decode/parse.
    peers = []
    for name, raw in captures.items():
        account = _ParserAccount(budget, raw)
        records = compiler._read_catalog_graph(account, source_name=name)
        child = records.graph
        if child is None or records.issues:
            reason = records.issues[0]["message"] if records.issues else "invalid child"
            raise ValueError(f"CAT recognition invalid peer {name}: {reason}")
        composition._refuse_fx9_materialized(child)
        peers.append(_Peer(name, raw, sha256(raw).hexdigest(), child, _peer_kind(child),
                           (account.longest, account.count, account.nodes)))
    score = composition._file(folder, score_name, ".song.json", max_bytes=64 * _KIB,
                              _catalog_budget=budget)
    with budget.temporary(4 * _MIB):
        form, depth = _score_form(score)
        direct = (form.get("format") == "nw13.instrument-sequence"
                  and type(form.get("version")) is int and form["version"] == 2)
        kinds = {peer.kind for peer in peers}
        typed = direct and "raster11.0.0" in kinds and "legacy" not in kinds
        if typed:
            if root_size > 64 * _KIB or len(document.nodes) > 64:
                raise ValueError("CAT typed root limits")
            if len(names) > 32 or len(peers) > 24 or budget.raw > 4 * _MIB:
                raise ValueError("CAT typed roster limits")
            if any(len(peer.source) > 512 * _KIB or peer.lexical_shape[0] > 256 * _KIB
                   or peer.lexical_shape[1] > 16384 or peer.lexical_shape[2] > 128
                   for peer in peers):
                raise ValueError("CAT typed peer limits")
            _typed_score_limits(form, len(score), depth)
        # Captured score currently has the 4 MiB lexical scope above.
        # Move that conservative decode/AST charge to the retained ledger
        # while the elected typed route still owns the parsed document.
        if typed:
            budget.retain(4 * _MIB)
    return _Recognition(
        "typed-candidate" if typed else "captured-legacy", names, tuple(peers),
        score, budget.raw, budget.kept, budget.peak, form if typed else None)
