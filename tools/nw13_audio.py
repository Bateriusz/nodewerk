#!/usr/bin/env python3
"""NW-13 versioned instrument/sequence payload and deterministic offline audio.

The public authoring payload is ``nw13.instrument-sequence`` version 2.  It
compiles to the compatible NWAS v2 or extended v3 container consumed by the shared
PackagePlayer/procedural-audio implementation, carrying waveform, seed,
envelope, filter, pan, bus and automation.  The preserved NWAS v1 decoder
remains byte-canonical for older payloads.  The sample clock is the
authoritative 48 kHz timeline.

This module never changes NWAS v1: ``tools.audio_song.compile_song`` remains
the normative v1 writer and ``decode_song`` preserves v1 while dispatching the
v2 and v3 containers.
"""

from __future__ import annotations

from bisect import bisect_left
from operator import attrgetter
import heapq
import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

import audio_song


FORMAT = "nw13.instrument-sequence"
VERSION = 2
TICK_RATE_HZ = 48_000
MAX_NWAS_EVENTS = 64
MAX_INSTRUMENTS = audio_song.MAX_NWAS_INSTRUMENTS
MAX_AUTOMATION_BUSES = audio_song.MAX_NWAS_AUTOMATION_BUSES
MAX_AUTOMATION_KEYS = audio_song.MAX_NWAS_AUTOMATION_KEYS
NWAS_V2_VERSION = audio_song.NWAS_V2_VERSION
WAVEFORM_CODES = audio_song.WAVEFORM_CODES
WAVEFORM_NAMES = audio_song.WAVEFORM_NAMES
BUS_CODES = audio_song.BUS_CODES
BUS_NAMES = audio_song.BUS_NAMES
NWAS_V2_HEADER = audio_song.NWAS_V2_HEADER
NWAS_V2_INSTRUMENT = audio_song.NWAS_V2_INSTRUMENT
NWAS_V2_NOTE = audio_song.NWAS_V2_NOTE
NWAS_V2_AUTOMATION_HEADER = audio_song.NWAS_V2_AUTOMATION_HEADER
NWAS_V2_AUTOMATION_KEY = audio_song.NWAS_V2_AUTOMATION_KEY


class AudioError(ValueError):
    def __init__(self, message: str, diagnostics: Sequence[dict[str, Any]] | None = None):
        super().__init__(message)
        self.diagnostics = list(diagnostics or [])


def _diagnostic(code: str, message: str, **fields: Any) -> dict[str, Any]:
    result = {
        "category": "audio_validation",
        "severity": "error",
        "code": code,
        "message": message,
    }
    result.update(fields)
    return result


def _number(value: Any, name: str, *, minimum: float | None = None, maximum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise AudioError(f"{name} must be finite")
    value = float(value)
    if minimum is not None and value < minimum:
        raise AudioError(f"{name} is below its minimum")
    if maximum is not None and value > maximum:
        raise AudioError(f"{name} is above its maximum")
    return value


def _integer(value: Any, name: str, *, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise AudioError(f"{name} is outside [{minimum}, {maximum}]")
    return value


WAVEFORMS = {"sine", "square", "saw", "triangle", "noise"}
FILTER_TYPES = {"one_pole_lowpass"}
BUSES = {"music", "effect"}


@dataclass(frozen=True)
class Envelope:
    attack_ticks: int = 240
    decay_ticks: int = 960
    sustain: float = 0.7
    release_ticks: int = 2400

    def level(self, age_samples: int, total_samples: int, sample_rate: int) -> float:
        attack = max(1, int(self.attack_ticks * sample_rate / TICK_RATE_HZ))
        decay = max(1, int(self.decay_ticks * sample_rate / TICK_RATE_HZ))
        release = max(1, int(self.release_ticks * sample_rate / TICK_RATE_HZ))
        if age_samples < attack:
            return age_samples / attack
        if age_samples < attack + decay:
            ratio = (age_samples - attack) / decay
            return 1.0 + (self.sustain - 1.0) * ratio
        remaining = total_samples - age_samples
        if remaining < release:
            return self.sustain * max(0.0, remaining / release)
        return self.sustain


@dataclass(frozen=True)
class Instrument:
    id: str
    waveform: str
    seed: int
    gain: float
    pan: float
    envelope: Envelope
    filter_type: str
    cutoff_hz: float


@dataclass(frozen=True)
class Note:
    tick: int
    duration: int
    frequency_millihz: int
    velocity: float
    instrument: str
    bus: str
    id: str


@dataclass(frozen=True)
class AutomationKey:
    tick: int
    value: float


@dataclass
class Sequence:
    duration_ticks: int
    instruments: dict[str, Instrument]
    notes: tuple[Note, ...]
    automation: dict[str, tuple[AutomationKey, ...]]
    source: dict[str, Any]

    def automation_at(self, bus: str, tick: float) -> float:
        keys = self.automation.get(bus)
        if not keys:
            return 1.0
        if tick <= keys[0].tick:
            return keys[0].value
        if tick >= keys[-1].tick:
            return keys[-1].value
        upper = bisect_left(keys, tick, lo=1, key=attrgetter("tick"))
        previous, current = keys[upper - 1], keys[upper]
        alpha = (tick - previous.tick) / (current.tick - previous.tick)
        return previous.value + (current.value - previous.value) * alpha


def _compile_instrument(document: Mapping[str, Any]) -> Instrument:
    identifier = document.get("id")
    if not isinstance(identifier, str) or not identifier:
        raise AudioError("instrument id must be a non-empty string")
    waveform = document.get("waveform", "sine")
    if waveform not in WAVEFORMS:
        raise AudioError(
            f"instrument {identifier} has unsupported waveform '{waveform}'",
            [_diagnostic("audio_invalid_instrument", "unsupported waveform", instrument_id=identifier)],
        )
    filter_doc = document.get("filter", {})
    if not isinstance(filter_doc, Mapping):
        raise AudioError(f"instrument {identifier}.filter must be an object")
    filter_type = filter_doc.get("type", "one_pole_lowpass")
    if filter_type not in FILTER_TYPES:
        raise AudioError(f"instrument {identifier} has unsupported filter '{filter_type}'")
    envelope_doc = document.get("envelope", {})
    if not isinstance(envelope_doc, Mapping):
        raise AudioError(f"instrument {identifier}.envelope must be an object")
    envelope = Envelope(
        attack_ticks=_integer(envelope_doc.get("attack_ticks", 240), "attack_ticks", minimum=0, maximum=0xFFFFFFFF),
        decay_ticks=_integer(envelope_doc.get("decay_ticks", 960), "decay_ticks", minimum=0, maximum=0xFFFFFFFF),
        sustain=_number(envelope_doc.get("sustain", 0.7), "sustain", minimum=0.0, maximum=1.0),
        release_ticks=_integer(envelope_doc.get("release_ticks", 2400), "release_ticks", minimum=0, maximum=0xFFFFFFFF),
    )
    return Instrument(
        id=identifier,
        waveform=str(waveform),
        seed=_integer(document.get("seed", 0), "seed", minimum=0, maximum=4294967295),
        gain=_number(document.get("gain", 0.5), "gain", minimum=0.0, maximum=1.0),
        pan=_number(document.get("pan", 0.0), "pan", minimum=-1.0, maximum=1.0),
        envelope=envelope,
        filter_type=str(filter_type),
        cutoff_hz=_number(filter_doc.get("cutoff_hz", 12000.0), "cutoff_hz", minimum=20.0, maximum=96000.0),
    )


def _require_encoded_size(size: int, maximum: int | None) -> None:
    if maximum is not None:
        if type(maximum) is not int or maximum <= 0:
            raise AudioError("max_encoded_bytes must be a positive integer")
        if size > maximum:
            raise AudioError("audio package section overflow", [_diagnostic(
                "audio_package_section_overflow", "NWAS cannot fit the package audio section",
                bytes=size, available=maximum)])


def expanded_tracks(document: Mapping[str, Any], *, max_encoded_bytes: int | None = None) -> list[dict[str, Any]]:
    return _expand_tracks(document, max_encoded_bytes=max_encoded_bytes)


def _track_bus(track):
    bus = track.get("bus", "music")
    if not isinstance(bus, str) or not bus:
        raise AudioError(f"track bus '{bus}' is unsupported")
    return bus


def _expand_tracks(document: Mapping[str, Any], *, max_encoded_bytes: int | None = None,
                   instruments=None, automation=None) -> list[dict[str, Any]]:
    """Resolve finite, non-recursive authored clips into canonical note rows once.

    Validate every repeat's time extent and the aggregate resource requirement
    before materializing even the first repeated event. A pattern cannot reference
    another pattern, and a pattern must contain a positive-duration note.
    """
    duration = _integer(document.get("duration_ticks"), "duration_ticks", minimum=1,
                        maximum=audio_song.MAX_EXACT_TICK)
    pattern_docs = document.get("patterns", [])
    tracks = document.get("tracks", [])
    budget = document.get("budget", {})
    if not isinstance(pattern_docs, list) or not isinstance(tracks, list) or not isinstance(budget, Mapping):
        raise AudioError("patterns/tracks must be arrays and budget must be an object")
    memory = budget.get("max_memory_bytes", 16 * 1024 * 1024)
    if type(memory) is not int or memory <= 0:
        raise AudioError("max_memory_bytes must be a positive integer")
    patterns = {}
    for definition in pattern_docs:
        if not isinstance(definition, Mapping) or set(definition) != {"id","length_ticks","notes"}:
            raise AudioError("pattern requires id, length_ticks and notes")
        name = definition["id"]
        if not isinstance(name, str) or not name or name in patterns:
            raise AudioError("invalid or duplicate pattern id")
        length = _integer(definition["length_ticks"], "pattern.length_ticks", minimum=1,
                          maximum=audio_song.MAX_EXACT_TICK)
        rows = definition["notes"]
        if not isinstance(rows, list) or not rows:
            raise AudioError("pattern requires a nonempty note list")
        for note in rows:
            if not isinstance(note, Mapping):
                raise AudioError("pattern note must be an object")
            t = _integer(note.get("tick"), "pattern.note.tick", minimum=0, maximum=length-1)
            _integer(note.get("duration"), "pattern.note.duration", minimum=1, maximum=min(0xffffffff,length-t))
        patterns[name] = length, rows
    plans = []
    total = 0
    for track in tracks:
        if not isinstance(track, Mapping) or not ({"notes","clips"} & track.keys()) or not isinstance(track.get("notes",[]),list) or not isinstance(track.get("clips",[]),list):
            raise AudioError("track notes/clips must be arrays")
        total += len(track.get("notes", []))
        clips = []
        for clip in track.get("clips", []):
            if not isinstance(clip,Mapping) or set(clip) - {"pattern","start_tick","repeat"}:
                raise AudioError("invalid clip")
            name = clip.get("pattern")
            if not isinstance(name,str) or name not in patterns:
                raise AudioError("clip references an unknown pattern")
            length, rows = patterns[name]
            start = _integer(clip.get("start_tick"), "clip.start_tick", minimum=0, maximum=duration-1)
            repeat = _integer(clip.get("repeat",1), "clip.repeat", minimum=1, maximum=(duration-start)//length)
            total += repeat * len(rows)
            clips.append((start, repeat, length, rows))
        plans.append((track, clips))
    # The repeat plan already gives the exact count and the buses with notes.
    # Use the same normalized metadata and wire layout as the encoder, before
    # allocating expanded note rows. No package bound is imposed by default.
    if max_encoded_bytes is not None:
        if total > 0xffffffff:
            raise AudioError("score count cannot be represented by NWAS uint32")
        if instruments is None:
            instruments = _compile_instruments(document)
        if automation is None:
            automation = _compile_automation(document, duration)
        buses = set()
        for track, clips in plans:
            bus = _track_bus(track)
            if track.get("notes") or clips:
                buses.add(bus)
        _, _, size = _wire_layout(duration, total, list(instruments.values()), buses, automation)
        _require_encoded_size(size, max_encoded_bytes)
    required = total * 128 + 4096
    if required > memory:
        raise AudioError("audio memory overflow", [_diagnostic("audio_memory_overflow",
            "expanded notes exceed the working-set budget; reduce repetitions or increase max_memory_bytes",
            bytes=required, available=memory)])
    return _materialize_tracks(plans)


def _materialize_tracks(plans) -> list[dict[str, Any]]:
    result = []
    for track, clips in plans:
        rows = list(track.get("notes", []))
        for c, (start, repeat, length, notes) in enumerate(clips):
            for r in range(repeat):
                for i,note in enumerate(notes):
                    rows.append({**note, "tick": start+r*length+note["tick"],
                                 "id": f"{track.get('id','track')}@{c}:{r}:{i}:{note.get('id','')}"})
        result.append({**{k:v for k,v in track.items() if k!="clips"}, "notes":rows})
    return result


def _compile_instruments(document):
    instruments_doc = document.get("instruments", [])
    if not isinstance(instruments_doc, list) or not instruments_doc:
        raise AudioError("sequence requires at least one instrument")
    instruments: dict[str, Instrument] = {}
    for entry in instruments_doc:
        if not isinstance(entry, Mapping):
            raise AudioError("instrument entries must be objects")
        instrument = _compile_instrument(entry)
        if instrument.id in instruments:
            raise AudioError(f"duplicate instrument id '{instrument.id}'")
        instruments[instrument.id] = instrument
    return instruments


def _compile_automation(document, duration):
    automation: dict[str, tuple[AutomationKey, ...]] = {}
    for entry in document.get("automation", []):
        if not isinstance(entry, Mapping):
            raise AudioError("automation entries must be objects")
        bus = entry.get("bus", "music")
        if not isinstance(bus, str) or not bus:
            raise AudioError(f"automation bus '{bus}' is unsupported")
        keys_doc = entry.get("keys", [])
        keys: list[AutomationKey] = []
        for key in keys_doc:
            if not isinstance(key, Mapping):
                raise AudioError("automation keys must be objects")
            keys.append(
                AutomationKey(
                    tick=_integer(key.get("tick"), "automation.tick", minimum=0, maximum=duration),
                    value=_number(key.get("value"), "automation.value", minimum=0.0, maximum=8.0),
                )
            )
        keys.sort(key=lambda key: key.tick)
        if bus in automation:
            raise AudioError(f"duplicate automation bus {bus!r}")
        automation[bus] = tuple(keys)
    return automation


def compile_sequence(document: Mapping[str, Any], *, max_encoded_bytes: int | None = None) -> Sequence:
    if not isinstance(document, Mapping):
        raise AudioError("sequence must be an object")
    if document.get("format") != FORMAT or document.get("version") != VERSION:
        raise AudioError(
            "sequence must use nw13.instrument-sequence version 2",
            [_diagnostic("audio_schema_version", "sequence must use nw13.instrument-sequence version 2")],
        )
    if document.get("tick_rate_hz", TICK_RATE_HZ) != TICK_RATE_HZ:
        raise AudioError("the authoritative audio tick rate is 48000 Hz")
    duration = _integer(document.get("duration_ticks"), "duration_ticks", minimum=1, maximum=audio_song.MAX_EXACT_TICK)
    instruments = _compile_instruments(document)
    automation = _compile_automation(document, duration) if max_encoded_bytes is not None else None
    notes: list[Note] = []
    tracks_doc = _expand_tracks(document, max_encoded_bytes=max_encoded_bytes,
                                instruments=instruments, automation=automation)
    if not isinstance(tracks_doc, list):
        raise AudioError("tracks must be an array")
    for track in tracks_doc:
        if not isinstance(track, Mapping):
            raise AudioError("track entries must be objects")
        bus = _track_bus(track)
        notes_doc = track.get("notes", [])
        if not isinstance(notes_doc, list):
            raise AudioError("track notes must be an array")
        for index, note_doc in enumerate(notes_doc):
            if not isinstance(note_doc, Mapping):
                raise AudioError("note entries must be objects")
            instrument_id = note_doc.get("instrument")
            if instrument_id not in instruments:
                raise AudioError(f"note references unknown instrument '{instrument_id}'")
            tick = _integer(note_doc.get("tick"), "note.tick", minimum=0, maximum=duration - 1)
            note_duration = _integer(note_doc.get("duration"), "note.duration", minimum=1, maximum=min(0xFFFFFFFF, duration - tick))
            frequency = _integer(note_doc.get("frequency_millihz"), "note.frequency_millihz", minimum=1, maximum=20_000_000)
            notes.append(
                Note(
                    tick=tick,
                    duration=note_duration,
                    frequency_millihz=frequency,
                    velocity=_number(note_doc.get("velocity", 1.0), "note.velocity", minimum=0.0, maximum=8.0),
                    instrument=str(instrument_id),
                    bus=str(bus),
                    id=str(note_doc.get("id", f"{track.get('id', 'track')}:{index}")),
                )
            )
    notes.sort(key=lambda note: (note.tick, note.id))
    if automation is None:
        automation = _compile_automation(document, duration)
    sequence = Sequence(duration, instruments, tuple(notes), automation, dict(document))
    _validate_budget(sequence, document.get("budget", {}))
    return sequence


def _validate_budget(sequence: Sequence, budget: Any) -> None:
    if not isinstance(budget, Mapping):
        budget = {}
    max_voices = budget.get("max_voices", 64)
    if type(max_voices) is not int or max_voices <= 0:
        raise AudioError("audio max_voices budget must be positive")
    # compile_sequence produces start-time order. A note ending at this tick
    # no longer occupies a slot. O(events log active), O(active) workspace.
    ends: list[int] = []
    maximum = 0
    for note in sequence.notes:
        while ends and ends[0] <= note.tick:
            heapq.heappop(ends)
        heapq.heappush(ends, note.tick + note.duration)
        maximum = max(maximum, len(ends))
    if maximum > max_voices:
        raise AudioError(
            "audio voice overflow",
            [_diagnostic("audio_voice_overflow", "reduce simultaneous notes or increase measured max_voices", voices=maximum, max_voices=max_voices)],
        )
    memory_budget = budget.get("max_memory_bytes", 16 * 1024 * 1024)
    estimated = (len(sequence.notes) * 128 + len(sequence.instruments) * 256 + 4096
                 + sum(64 + len(keys) * 32 for keys in sequence.automation.values()) + maximum * 128)
    if type(memory_budget) is not int or estimated > memory_budget:
        raise AudioError(
            "audio memory overflow",
            [_diagnostic("audio_memory_overflow", "reduce score working set or increase max_memory_bytes", bytes=estimated, available=memory_budget)],
        )


def _milli(value: float) -> int:
    return int(round(value * 1000.0))


def _wire_layout(duration, note_count, instrument_list, note_buses, automation):
    """One layout/size authority for counted repeats and normalized notes."""
    if not note_count:
        raise AudioError(
            "audio event underflow",
            [_diagnostic("audio_event_underflow", "NWAS requires at least one event")],
        )
    names = note_buses | automation.keys()
    codes = dict(BUS_CODES)
    codes.update({name: index for index, name in enumerate(sorted(names - codes.keys()), 2)})
    scalable = (note_count > MAX_NWAS_EVENTS or len(instrument_list) > MAX_INSTRUMENTS
        or len(codes) > 2 or any(len(keys) > MAX_AUTOMATION_KEYS for keys in automation.values())
        or duration > audio_song.MAX_SONG_TICKS or any(
            max(i.envelope.attack_ticks,i.envelope.decay_ticks,i.envelope.release_ticks) > audio_song.MAX_SONG_TICKS for i in instrument_list))
    if max(note_count,len(instrument_list),len(codes),len(automation),
           *(len(k) for k in automation.values())) > 0xffffffff:
        raise AudioError("score count cannot be represented by NWAS uint32")
    header = audio_song.NWAS_V3_HEADER if scalable else NWAS_V2_HEADER
    note = audio_song.NWAS_V3_NOTE if scalable else NWAS_V2_NOTE
    curve = audio_song.NWAS_V3_CURVE if scalable else NWAS_V2_AUTOMATION_HEADER
    key = audio_song.NWAS_V3_KEY if scalable else NWAS_V2_AUTOMATION_KEY
    size = (header.size + len(instrument_list) * NWAS_V2_INSTRUMENT.size
            + note_count * note.size
            + sum(curve.size + len(keys) * key.size for keys in automation.values()))
    return codes, scalable, size


def _encoding_layout(sequence: Sequence):
    instrument_list = list(sequence.instruments.values())
    instrument_index = {instrument.id: index for index, instrument in enumerate(instrument_list)}
    codes, scalable, size = _wire_layout(sequence.duration_ticks, len(sequence.notes),
                                         instrument_list, {note.bus for note in sequence.notes},
                                         sequence.automation)
    return instrument_list, instrument_index, codes, scalable, size


def _encode_v2(sequence: Sequence, *, max_encoded_bytes: int | None = None) -> bytes:
    """Encode NWAS v2 or v3, optionally enforcing the enclosing section size."""
    instrument_list, instrument_index, codes, scalable, size = _encoding_layout(sequence)
    _require_encoded_size(size, max_encoded_bytes)
    instruments = b"".join(
        NWAS_V2_INSTRUMENT.pack(
            WAVEFORM_CODES[instrument.waveform],
            instrument.seed,
            _milli(instrument.gain),
            _milli(instrument.pan),
            instrument.envelope.attack_ticks,
            instrument.envelope.decay_ticks,
            _milli(instrument.envelope.sustain),
            instrument.envelope.release_ticks,
            int(round(instrument.cutoff_hz)),
            0 if instrument.filter_type == "one_pole_lowpass" else 1,
        )
        for instrument in instrument_list
    )
    notes = b"".join(
        (audio_song.NWAS_V3_NOTE if scalable else NWAS_V2_NOTE).pack(
            note.tick,
            note.duration,
            note.frequency_millihz,
            _milli(note.velocity),
            instrument_index[note.instrument],
            codes[note.bus],
            *(() if scalable else (0,)),
        )
        for note in sequence.notes
    )
    automation_parts = []
    curves = sequence.automation.items()
    if scalable:
        curves = sorted(curves, key=lambda item: codes[item[0]])
    for bus, keys in curves:
        if scalable:
            automation_parts.append(audio_song.NWAS_V3_CURVE.pack(codes[bus],len(keys)))
            automation_parts.extend(audio_song.NWAS_V3_KEY.pack(key.tick,_milli(key.value)) for key in keys)
        else:
            automation_parts.append(NWAS_V2_AUTOMATION_HEADER.pack(codes[bus],0,0,len(keys)))
            automation_parts.extend(NWAS_V2_AUTOMATION_KEY.pack(key.tick,_milli(key.value),0) for key in keys)
    encoded = b"".join(
        [
            (audio_song.NWAS_V3_HEADER if scalable else NWAS_V2_HEADER).pack(b"NWAS", 3 if scalable else 2,
                sequence.duration_ticks, len(sequence.notes),len(instrument_list),len(sequence.automation),
                *((len(codes),) if scalable else ())),
            instruments,
            notes,
            *automation_parts,
        ]
    )
    if len(encoded) != size:
        raise AudioError("NWAS encoding size disagrees with selected layout")
    _require_encoded_size(len(encoded), max_encoded_bytes)
    return encoded


def compile_to_nwas(sequence: Sequence | Mapping[str, Any], *, max_encoded_bytes: int | None = None) -> bytes:
    """Compile procedural audio; package callers pass the existing section bound."""
    if not isinstance(sequence, Sequence):
        sequence = compile_sequence(sequence, max_encoded_bytes=max_encoded_bytes)
    return _encode_v2(sequence, max_encoded_bytes=max_encoded_bytes)


def decode_nwas(payload: bytes) -> dict[str, Any]:
    """Decode NWAS v1 (preserved) or NWAS v2 (shared procedural audio)."""
    try:
        return audio_song.decode_song(payload)
    except ValueError as exc:
        raise AudioError(str(exc)) from exc


def _waveform(instrument: Instrument, phase: float, sample_index: int) -> float:
    if instrument.waveform == "sine":
        return math.sin(math.tau * phase)
    if instrument.waveform == "square":
        return 1.0 if phase < 0.5 else -1.0
    if instrument.waveform == "saw":
        return phase * 2.0 - 1.0
    if instrument.waveform == "triangle":
        return 1.0 - 4.0 * abs(phase - 0.5)
    if instrument.waveform == "noise":
        value = (sample_index + instrument.seed * 0x9E3779B9) & 0xFFFFFFFF
        value = (value ^ (value >> 16)) * 0x7FEB352D & 0xFFFFFFFF
        value = (value ^ (value >> 15)) * 0x846CA68B & 0xFFFFFFFF
        value ^= value >> 16
        return (value / 4294967295.0) * 2.0 - 1.0
    raise AudioError(f"unsupported waveform '{instrument.waveform}'")


def _pan_gains(pan: float) -> tuple[float, float]:
    angle = (pan + 1.0) * math.pi * 0.25
    return math.cos(angle), math.sin(angle)


def render_pcm(
    sequence: Sequence | Mapping[str, Any],
    *,
    sample_rate: int = TICK_RATE_HZ,
    first_sample: int = 0,
    sample_count: int | None = None,
    channels: int = 2,
) -> list[int]:
    """Render signed PCM16, identical across chunk partitions."""
    if not isinstance(sequence, Sequence):
        sequence = compile_sequence(sequence)
    if sample_rate != TICK_RATE_HZ:
        raise AudioError("the authoritative sample clock is 48000 Hz")
    if channels not in {1, 2}:
        raise AudioError("channels must be 1 or 2")
    if first_sample < 0:
        raise AudioError("first_sample must be non-negative")
    duration_samples = sequence.duration_ticks
    if sample_count is None:
        sample_count = max(0, duration_samples - first_sample)
    if sample_count < 0 or first_sample + sample_count > duration_samples:
        raise AudioError("render range exceeds the sequence duration")
    voices = []
    for note in sequence.notes:
        start = note.tick
        end = note.tick + note.duration
        if end <= first_sample or start >= first_sample + sample_count:
            continue
        instrument = sequence.instruments[note.instrument]
        voices.append(
            {
                "note": note,
                "instrument": instrument,
                "start": start,
                "end": max(start + 1, end),
                "left_gain": _pan_gains(instrument.pan)[0],
                "right_gain": _pan_gains(instrument.pan)[1],
                "filter_state": 0.0,
                "warming_filter": 0.0,
                "alpha": 1.0 / (1.0 + sample_rate / (math.tau * instrument.cutoff_hz)),
            }
        )
    def advance_filter(voice, sample):
        age = sample - voice["start"]
        note = voice["note"]
        instrument = voice["instrument"]
        phase = age * note.frequency_millihz / 1000.0 / sample_rate % 1.0
        raw = _waveform(instrument, phase, sample)
        if age % sample_rate == 0:
            voice["filter_state"] = voice["warming_filter"]
            voice["warming_filter"] = 0.0
        alpha = voice["alpha"]
        voice["filter_state"] += alpha * (raw - voice["filter_state"])
        voice["warming_filter"] += alpha * (raw - voice["warming_filter"])
        return voice["filter_state"]

    for voice in voices:
        start = voice["start"]
        block = (first_sample - start) // sample_rate
        begin = start + max(0, block - 1) * sample_rate
        for sample in range(begin, first_sample):
            advance_filter(voice, sample)
    output: list[int] = []
    active = []
    next_voice = 0
    for frame in range(sample_count):
        sample = first_sample + frame
        left = 0.0
        right = 0.0
        active = [v for v in active if v["end"] > sample]
        while next_voice < len(voices) and voices[next_voice]["start"] <= sample:
            active.append(voices[next_voice])
            next_voice += 1
        for voice in active:
            start = voice["start"]
            end = voice["end"]
            if sample < start or sample >= end:
                continue
            note = voice["note"]
            instrument = voice["instrument"]
            age = sample - start
            total = end - start
            envelope = instrument.envelope.level(age, total, sample_rate)
            state = advance_filter(voice, sample)
            if not math.isfinite(state) or abs(state) > 1.0e6:
                raise AudioError(
                    "audio filter state overflow",
                    [_diagnostic("audio_filter_state_overflow", "filter state became non-finite or unbounded", note_id=note.id)],
                )
            bus = sequence.automation_at(note.bus, sample)
            amplitude = state * envelope * note.velocity * instrument.gain * bus
            left += amplitude * voice["left_gain"]
            right += amplitude * voice["right_gain"]
        left = max(-1.0, min(1.0, left))
        right = max(-1.0, min(1.0, right))
        if channels == 1:
            output.append(int(round((left + right) * 0.5 * 32767.0)))
        else:
            output.append(int(round(left * 32767.0)))
            output.append(int(round(right * 32767.0)))
    return output


def render_in_chunks(
    sequence: Sequence | Mapping[str, Any],
    chunk_sizes: Iterable[int],
    *,
    sample_rate: int = TICK_RATE_HZ,
    channels: int = 2,
) -> list[int]:
    """Render using explicit chunk partitions; must equal one-shot rendering."""
    if not isinstance(sequence, Sequence):
        sequence = compile_sequence(sequence)
    output: list[int] = []
    first = 0
    for size in chunk_sizes:
        if size <= 0:
            raise AudioError("chunk sizes must be positive")
        output.extend(render_pcm(sequence, sample_rate=sample_rate, first_sample=first, sample_count=size, channels=channels))
        first += size
    return output


def cue_samples(sequence: Sequence | Mapping[str, Any], *, sample_rate: int = TICK_RATE_HZ) -> list[dict[str, Any]]:
    if not isinstance(sequence, Sequence):
        sequence = compile_sequence(sequence)
    result = []
    for note in sequence.notes:
        result.append(
            {
                "id": note.id,
                "tick": note.tick,
                "sample": (note.tick * sample_rate + TICK_RATE_HZ - 1) // TICK_RATE_HZ,
                "bus": note.bus,
            }
        )
    return result


def audiovisual_alignment(
    sequence: Sequence | Mapping[str, Any],
    *,
    frame_rate: int = 60,
    sample_rate: int = TICK_RATE_HZ,
) -> dict[str, Any]:
    if not isinstance(sequence, Sequence):
        sequence = compile_sequence(sequence)
    samples_per_frame = sample_rate / frame_rate
    deltas = []
    for cue in cue_samples(sequence, sample_rate=sample_rate):
        frame_index = round(cue["tick"] * frame_rate / TICK_RATE_HZ)
        frame_sample = round(frame_index * samples_per_frame)
        deltas.append(abs(cue["sample"] - frame_sample))
    maximum = max(deltas, default=0.0)
    return {
        "maximum_delta_samples": maximum,
        "within_one_frame": maximum <= samples_per_frame + 1.0e-9,
        "samples_per_frame": samples_per_frame,
    }


@dataclass
class TransportCues:
    generation: int = 0
    emitted: set[tuple[int, str]] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.emitted is None:
            self.emitted = set()

    def reset(self) -> None:
        self.generation += 1
        self.emitted.clear()

    def cue(self, cue_id: str, once: bool = True) -> bool:
        key = (self.generation, cue_id)
        if once and key in self.emitted:
            return False
        self.emitted.add(key)
        return True


def canonical_bytes(document: Mapping[str, Any]) -> bytes:
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("utf-8")


def semantic_hash(document: Mapping[str, Any]) -> str:
    return "sha256:v1:" + hashlib.sha256(canonical_bytes(document)).hexdigest()

