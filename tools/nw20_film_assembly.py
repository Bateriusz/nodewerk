"""Bind the Cube's editable score and visual sources on one 48 kHz clock.

This command stages verified authoring inputs, not a playable release. It
compiles the tracked editable score without an Ogg decoder, external reference
checkout, or extra Python dependencies.
"""
from argparse import ArgumentParser
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path

import audio_song
import nw03_compiler
import nw13_audio
import nw13_film

INPUT = "productions/nw20/the_cube.assembly.json"
TIMELINE = "docs/nw20/timeline.json"
TIMELINE_SHA = "48ac50bb14fa731c4d23045f675b2238db3d01f522bdd7ab0776a72c1449b4a1"
TITLES = "productions/nw20/title-layers.json"
SONG = "productions/nw20/the_cube.song.json"
AUTHORING_REVISION = "39e534c7fb432e67fae3c01e2f2a6d3d450c22a8"
SCORE_SHA = "ec311c7965a7ca03e35630ca5bcb8c92cb57e653b6155cae05a7151c71bf2d77"
SCORE_FRAMES = 10_368_023
SCORE_EVENTS = 59_787
SCORE_VOICES = 13
SCORE_BYTES = 1_674_228
SCORE_LICENSE = "CC-BY-SA-3.0"
SCORE_ATTRIBUTION = "Sopho by paniq, from Farbrausch fr-062: the cube; adapted to Nodewerk procedural synthesis"
SAMPLE_RATE = 48_000
CANVAS = (1920, 1080)
CODA = "nodewerk-remake-credit"
SILENCE_FRAMES = 2 * SAMPLE_RATE


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _source(root, path):
    # All callers have already matched path to a fixed/derived repository
    # name. Refuse linked inputs so those names bind the checked-out sources.
    child = root
    for part in path.split("/"):
        child /= part
        _require(not child.is_symlink(), f"linked assembly source: {path}")
    _require(child.is_file(), f"missing assembly source: {path}")
    return child.read_bytes()


def _object(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _invalid_constant(name):
    raise ValueError(f"invalid JSON constant: {name}")


def _json(data):
    doc = json.loads(data, object_pairs_hook=_object, parse_constant=_invalid_constant)
    _require(isinstance(doc, dict), "expected an assembly JSON object")
    return doc


@dataclass(frozen=True)
class Cue:
    id: str
    frame_begin: int
    frame_end: int
    manifest: str | None = None
    graph_sha256: str | None = None


@dataclass(frozen=True)
class Frame:
    sample: int
    cue: str
    local_tick: int
    score_sample: int | None
    overlays: tuple[str, ...]
    visual_source_bound: bool


@dataclass(frozen=True)
class Assembly:
    timeline: bytes
    score: bytes
    cues: tuple[Cue, ...]
    overlays: tuple[Cue, ...]
    coda: Cue
    coda_title: str
    title_layers: tuple[dict, ...]

    def frame(self, sample):
        _require(type(sample) is int and sample >= 0, "integer sample coordinate required")
        if sample >= self.coda.frame_end:
            return None
        if sample >= self.coda.frame_begin:
            return Frame(sample, self.coda.id, sample - self.coda.frame_begin, None, (), self.coda.manifest is not None)
        clip = next(c for c in self.cues if c.frame_begin <= sample < c.frame_end)
        overlays = tuple(c.id for c in self.overlays if c.frame_begin <= sample < c.frame_end)
        return Frame(sample, clip.id, sample - clip.frame_begin, sample, overlays, clip.manifest is not None)

    def inputs(self):
        # Readiness is about authored inputs, not whether a WARP or production
        # renderer has consumed them. An unresolved cue is never implicit black.
        return {
            "format": "nw20.verified-assembly-inputs",
            "version": 1,
            "delivery_state": "authoring-inputs-only",
            "sample_rate_hz": SAMPLE_RATE,
            "canvas": list(CANVAS),
            "timeline_sha256": sha256(self.timeline).hexdigest(),
            "score": {
                "file": "score.nwas", "authoring_revision": AUTHORING_REVISION,
                "sha256": sha256(self.score).hexdigest(), "frames": SCORE_FRAMES,
                "bytes": len(self.score), "nwas_version": 3, "events": SCORE_EVENTS, "peak_voices": SCORE_VOICES,
                "license": SCORE_LICENSE, "attribution": SCORE_ATTRIBUTION,
            },
            "clips": [asdict(c) for c in self.cues],
            "overlays": [asdict(c) for c in self.overlays],
            "coda": {**asdict(self.coda), "title": self.coda_title, "audio": "digital-silence"},
            "presentation_end_exclusive": self.coda.frame_end,
        }


def _clip_digest(root, cue, manifest):
    visual_id = "c_outro" if cue.id == "; outro" else cue.id
    prefix = f"productions/nw20/{visual_id}"
    _require(manifest == prefix + ".production.json", f"wrong source binding: {cue.id}")
    spec = _json(_source(root, manifest))
    _require(spec.get("format") == "nw13.production" and spec.get("version") == 1
             and spec.get("id") == "nw20." + visual_id
             and all(spec.get(kind) == prefix + "." + kind + ".json" for kind in ("geometry", "scene", "song"))
             and spec.get("graph") == prefix + ".nwgraph", f"wrong film graph identity: {cue.id}")
    rendering = spec.get("rendering")
    _require(isinstance(rendering, dict) and (rendering.get("width"), rendering.get("height")) == CANVAS,
             f"film canvas mismatch: {cue.id}")
    # Deliberately pass no scene-local song. These production graphs describe
    # visuals only in the unified assembly. Isolated players keep their scores.
    graph = nw13_film.import_graph(_json(_source(root, spec["geometry"])),
                                  _json(_source(root, spec["scene"])),
                                  spec, source_name=spec["graph"])
    document, diagnostics = nw03_compiler.parse_graph_text(graph, source_name=spec["graph"])
    _require(document is not None and not diagnostics, f"unusable film graph: {cue.id}")
    roots = nw03_compiler._reachable_shader_roots(document)
    _require(len(roots) == 1 and roots[0].operator_id == nw13_film.OPERATOR,
             f"expected one visual film root: {cue.id}")
    _, _, _, scene, _, _ = nw13_film.read_film(document, roots[0])
    _require(scene.duration_ticks == cue.frame_end - cue.frame_begin,
             f"scene does not cover its source cue: {cue.id}")
    return sha256(graph.encode("utf-8")).hexdigest()


def _compile_score(root):
    doc = _json(_source(root, SONG))
    _require(doc.get("tick_rate_hz") == SAMPLE_RATE and doc.get("duration_ticks") == SCORE_FRAMES,
             "score does not use the exact source clock")
    score = nw13_audio.compile_to_nwas(doc)
    _require(len(score) == SCORE_BYTES and sha256(score).hexdigest() == SCORE_SHA,
             "edited score does not match the accepted procedural transcription")
    decoded = audio_song.decode_song(score)
    _require(decoded["version"] == 3 and decoded["duration_ticks"] == SCORE_FRAMES
             and len(decoded["notes"]) == SCORE_EVENTS and audio_song.peak_voices(decoded) == SCORE_VOICES,
             "accepted score does not match the NWAS event/voice contract")
    return score


def load(root):
    root = root.resolve(strict=True)
    spec = _json(_source(root, INPUT))
    _require(set(spec) == {"format", "version", "id", "timeline", "canvas", "score", "clips", "coda", "titles"}
             and spec["format"] == "nw20.film-assembly" and type(spec["version"]) is int and spec["version"] == 1
             and spec["id"] == "nw20.the_cube" and spec["timeline"] == TIMELINE
             and spec["titles"] == TITLES and spec["canvas"] == list(CANVAS) and all(type(v) is int for v in spec["canvas"]),
             "invalid Cube assembly")
    expected_score = {
        "song": SONG, "authoring_revision": AUTHORING_REVISION, "sample_rate_hz": SAMPLE_RATE,
        "frames": SCORE_FRAMES, "nwas_version": 3, "nwas_bytes": SCORE_BYTES,
        "nwas_sha256": SCORE_SHA, "events": SCORE_EVENTS, "peak_voices": SCORE_VOICES,
        "license": SCORE_LICENSE, "attribution": SCORE_ATTRIBUTION,
    }
    score_spec = spec["score"]
    _require(score_spec == expected_score
             and all(type(score_spec[k]) is type(v) for k, v in expected_score.items()),
             "wrong accepted score identity")
    coda = spec["coda"]
    _require(coda == {"id": CODA, "title": "Remake made with Nodewerk", "silence_frames": SILENCE_FRAMES,
                      "presentation": "centered-white-on-black"} and type(coda["silence_frames"]) is int,
             "coda must be a distinct centered silent credit")
    raw = _source(root, TIMELINE)
    _require(sha256(raw).hexdigest() == TIMELINE_SHA, "assembly must use the exact original cue clock")
    timing = _json(raw)
    clips = spec["clips"]
    _require(isinstance(clips, dict) and clips.keys() <= {row["store"] for row in timing["primary"]},
             "unknown cue in assembly")
    cursor = 0
    cues = []
    for row in timing["primary"]:
        cue = Cue(row["store"], row["startTick"], row["endTick"])
        _require(cue.frame_begin == cursor < cue.frame_end, "primary cues are not contiguous")
        if cue.id in clips:
            manifest = clips[cue.id]
            cue = Cue(cue.id, cue.frame_begin, cue.frame_end, manifest, _clip_digest(root, cue, manifest))
        cues.append(cue)
        cursor = cue.frame_end
    _require(cursor == timing["durationTicks"] == SCORE_FRAMES and timing["sampleRate"] == SAMPLE_RATE,
             "score and final primary cue must end on the same sample")
    layers=tuple(_json(_source(root,TITLES))["layers"])
    _require(len(layers)==len(timing["overlays"]), "incomplete title schedule")
    overlays=[]
    for layer,row in zip(layers,timing["overlays"],strict=True):
        _require((layer["id"],layer["start"],layer["end"])==(row["store"],row["startTick"],row["endTick"]),
                 "title source clock mismatch")
        overlays.append(Cue(layer["id"],layer["start"],layer["end"],TITLES))
    return Assembly(raw, _compile_score(root), tuple(cues), tuple(overlays),
                    Cue(CODA, cursor, cursor + SILENCE_FRAMES, INPUT), coda["title"],layers)


def stage(root, out):
    assembly = load(root)
    out.mkdir(parents=True, exist_ok=False)
    (out / "score.nwas").write_bytes(assembly.score)
    (out / "assembly-inputs.json").write_bytes(
        (json.dumps(assembly.inputs(), indent=2) + "\n").encode("utf-8"))
    return assembly


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, required=True, help="new directory for assembly inputs (not players)")
    args = parser.parse_args()
    try:
        assembly = stage(args.root, args.out)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Cube assembly: {error}\n")
    print(f"Cube authoring inputs: accepted NWAS frames {SCORE_FRAMES}, "
          f"silent coda {SILENCE_FRAMES}, presentation end {assembly.coda.frame_end}; "
          f"visual inputs {sum(c.manifest is not None for c in assembly.cues)}/{len(assembly.cues)}; not a player")


if __name__ == "__main__":
    main()
