"""Authoring-only, atomic retiming of existing film object keys."""

from __future__ import annotations

from collections import Counter, defaultdict
import copy
from dataclasses import dataclass, field
import json
from typing import Any, Sequence

from nw08_editor import EditorError, GraphEditorSession

CHANNELS = frozenset({"transform.position", "transform.rotation"})


@dataclass(frozen=True, order=True)
class FilmKeyRef:
    object_id: str
    channel: str
    tick: int


@dataclass(frozen=True)
class FilmKeyCatalog:
    """Exact selectable identities from one editor session and snapshot."""

    node_id: str
    duration_ticks: int
    keys: tuple[FilmKeyRef, ...]
    ambiguous: tuple[FilmKeyRef, ...]
    _session: GraphEditorSession = field(repr=False)
    _generation: int = field(repr=False)
    _scene_token: str = field(repr=False)


def _scene_token(session: GraphEditorSession, node_id: str) -> str:
    node = session.node(node_id)
    if node.operator_id != "nw.shader.film":
        raise EditorError("select a film node")
    tokens = node.params.get("scene", ())
    if len(tokens) != 1 or not isinstance(tokens[0], str):
        raise EditorError("film node must contain one versioned scene document")
    return tokens[0]


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"ambiguous repeated film scene field '{key}'")
        result[key] = value
    return result


def _tracks(scene: dict[str, Any]):
    for obj in scene["objects"]:
        for track in obj.get("tracks", ()):
            if track["channel"] in CHANNELS:
                yield (obj["id"], track["channel"]), track["keys"]


def key_catalog(session: GraphEditorSession, node_id: str) -> FilmKeyCatalog:
    from nw13_scene import compile_scene

    token = _scene_token(session, node_id)
    try:
        scene = json.loads(token, object_pairs_hook=_unique_fields)
        compiled = compile_scene(scene)
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
        raise EditorError(f"invalid film scene: {exc}") from exc
    keys = []
    ambiguous = []
    for (object_id, channel), track in _tracks(scene):
        for tick, count in Counter(key["tick"] for key in track).items():
            (keys if count == 1 else ambiguous).append(FilmKeyRef(object_id, channel, tick))
    return FilmKeyCatalog(node_id, compiled.duration_ticks, tuple(sorted(keys)),
                          tuple(sorted(ambiguous)), session, session.snapshot_generation, token)


def _check_current(session: GraphEditorSession, catalog: FilmKeyCatalog) -> None:
    if (not isinstance(catalog, FilmKeyCatalog) or catalog._session is not session
            or catalog._generation != session.snapshot_generation
            or catalog._scene_token != _scene_token(session, catalog.node_id)):
        raise EditorError("stale film key selection; reopen Retime Film Keys")


def retimed_scene(session: GraphEditorSession, catalog: FilmKeyCatalog,
                  refs: Sequence[FilmKeyRef], offset_ticks: int) -> str:
    """Return an admitted candidate; never write a graph, history or preview state."""
    from nw13_film import admit_film

    _check_current(session, catalog)
    if type(offset_ticks) is not int:
        raise EditorError("retime offset must be an integer number of action ticks")
    if not isinstance(refs, Sequence) or not refs:
        raise EditorError("select at least one film key")
    selected: dict[tuple[str, str], set[int]] = defaultdict(set)
    available = set(catalog.keys)
    ambiguous = set(catalog.ambiguous)
    for ref in refs:
        if (not isinstance(ref, FilmKeyRef) or not isinstance(ref.object_id, str)
                or not isinstance(ref.channel, str) or type(ref.tick) is not int
                or ref.channel not in CHANNELS):
            raise EditorError("invalid film key: select an object position or rotation tick")
        label = f"{ref.object_id} {ref.channel} at {ref.tick}"
        if ref in ambiguous:
            raise EditorError(f"ambiguous film key: {label}")
        if ref not in available:
            raise EditorError(f"unknown film key: {label}")
        ticks = selected[(ref.object_id, ref.channel)]
        if ref.tick in ticks:
            raise EditorError(f"duplicate film key selection: {label}")
        if not 0 <= ref.tick + offset_ticks <= catalog.duration_ticks:
            raise EditorError(f"retime destination for {label} is outside 0..{catalog.duration_ticks}")
        ticks.add(ref.tick)
    if offset_ticks == 0:
        return catalog._scene_token

    # Each track sees the original selection before any move. Moving to a tick
    # vacated by another selected key is allowed, but replacing any stationary
    # key is not. Stable sort preserves pre-existing unselected duplicate order.
    scene = json.loads(catalog._scene_token)
    for (object_id, channel), keys in _tracks(scene):
        moving = selected.get((object_id, channel))
        if not moving:
            continue
        stationary = {key["tick"] for key in keys} - moving
        collisions = {tick + offset_ticks for tick in moving} & stationary
        if collisions:
            raise EditorError(f"retime collision: {object_id} {channel} at {min(collisions)}")
        for key in keys:
            if key["tick"] in moving:
                key["tick"] += offset_ticks
        keys.sort(key=lambda key: key["tick"])

    # A structurally legal move can still violate production motion/float32
    # constraints. Reuse normal admission before scheduling the one editor edit.
    try:
        token = json.dumps(scene, sort_keys=True, separators=(",", ":"), allow_nan=False)
        candidate = copy.deepcopy(session.document)
        node = candidate.nodes[catalog.node_id]
        node.params["scene"] = [token]
        admit_film(candidate, node)
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
        raise EditorError(f"retime rejected by film compiler: {exc}") from exc
    _check_current(session, catalog)
    return token
