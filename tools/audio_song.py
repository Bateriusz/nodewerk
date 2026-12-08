"""Compile NWAS v1 and decode the shared NWAS v1/v2 audio containers."""
import argparse
import json
import heapq
import struct
from pathlib import Path

NWAS_MAGIC = b"NWAS"
NWAS_V2_VERSION = 2
NWAS_V3_VERSION = 3
MAX_EXACT_TICK = (1 << 53) - 1
NWAS_V3_HEADER = struct.Struct("<4sIQIIII")
NWAS_V3_NOTE = struct.Struct("<QIIIII")
NWAS_V3_CURVE = struct.Struct("<II")
NWAS_V3_KEY = struct.Struct("<QI")
MAX_NWAS_EVENTS = 64
MAX_NWAS_INSTRUMENTS = 64
MAX_NWAS_AUTOMATION_BUSES = 8
MAX_NWAS_AUTOMATION_KEYS = 64
MAX_SONG_TICKS = 48000 * 3600
WAVEFORM_CODES = {"sine": 0, "square": 1, "saw": 2, "triangle": 3, "noise": 4}
WAVEFORM_NAMES = {value: key for key, value in WAVEFORM_CODES.items()}
BUS_CODES = {"music": 0, "effect": 1}
BUS_NAMES = {value: key for key, value in BUS_CODES.items()}
NWAS_V2_HEADER = struct.Struct("<4sIQIII")
NWAS_V2_INSTRUMENT = struct.Struct("<IIIiIIIIII")
NWAS_V2_NOTE = struct.Struct("<QIIIHBB")
NWAS_V2_AUTOMATION_HEADER = struct.Struct("<BBHI")
NWAS_V2_AUTOMATION_KEY = struct.Struct("<QII")

def compile_song(model):
    if not isinstance(model, dict) or set(model) != {"version", "duration_ticks", "events"}:
        raise ValueError("invalid song fields")
    def integer(value, low, high):
        if type(value) is not int or not low <= value <= high:
            raise ValueError("song integer out of range")
        return value
    integer(model["version"], 1, 1)
    duration = integer(model["duration_ticks"], 1, 48000 * 3600)
    events = model["events"]
    if not isinstance(events, list) or not 1 <= len(events) <= 64:
        raise ValueError("invalid event count")
    result = bytearray(struct.pack("<4sIQI", b"NWAS", 1, duration, len(events)))
    previous = 0
    for e in events:
        if not isinstance(e, dict) or set(e) != {"tick", "duration", "frequency_millihz", "gain"}:
            raise ValueError("invalid event fields")
        tick = integer(e["tick"], previous, duration - 1)
        length = integer(e["duration"], 1, duration - tick)
        frequency = integer(e["frequency_millihz"], 1, 20_000_000)
        gain = integer(e["gain"], 1, 32767)
        result += struct.pack("<QIII", tick, length, frequency, gain)
        previous = tick
    return bytes(result)

def _decode_v1(payload):
    if not isinstance(payload, bytes) or len(payload) < 20:
        raise ValueError("truncated NWAS payload")
    magic, version, duration, count = struct.unpack_from("<4sIQI", payload)
    if magic != b"NWAS" or not 1 <= count <= 64 or len(payload) != 20 + 20 * count:
        raise ValueError("invalid NWAS header or length")
    events = []
    for offset in range(20, len(payload), 20):
        tick, length, frequency, gain = struct.unpack_from("<QIII", payload, offset)
        events.append({"tick": tick, "duration": length,
                       "frequency_millihz": frequency, "gain": gain})
    model = {"version": version, "duration_ticks": duration, "events": events}
    if compile_song(model) != payload:
        raise ValueError("noncanonical NWAS payload")
    return model

def decode_v2(payload, *, scalable=False):
    """Decode the shared NWAS v2 instrument/sequence container."""
    layout = NWAS_V3_HEADER if scalable else NWAS_V2_HEADER
    if not isinstance(payload, bytes) or len(payload) < layout.size:
        raise ValueError("truncated NWAS sequence header")
    magic, version, duration, note_count, instrument_count, automation_count, *extra = layout.unpack_from(payload)
    buses = extra[0] if scalable else 2
    if magic != NWAS_MAGIC or version != (3 if scalable else 2):
        raise ValueError("invalid NWAS sequence header")
    if not 1 <= duration <= (MAX_EXACT_TICK if scalable else MAX_SONG_TICKS) or not note_count:
        raise ValueError("invalid NWAS duration or note count")
    if not instrument_count or not buses or automation_count > buses:
        raise ValueError("invalid NWAS instrument or automation count")
    if not scalable and (note_count > MAX_NWAS_EVENTS or instrument_count > MAX_NWAS_INSTRUMENTS):
        raise ValueError("invalid NWAS v2 instrument or note count")
    note_layout = NWAS_V3_NOTE if scalable else NWAS_V2_NOTE
    key_layout = NWAS_V3_KEY if scalable else NWAS_V2_AUTOMATION_KEY
    offset = layout.size
    if instrument_count * 40 + note_count * note_layout.size + automation_count * 8 > len(payload) - offset:
        raise ValueError("truncated NWAS sequence records")
    instruments = []
    for _ in range(instrument_count):
        if offset + NWAS_V2_INSTRUMENT.size > len(payload):
            raise ValueError("truncated NWAS v2 instrument")
        waveform, seed, gain_milli, pan_milli, attack, decay, sustain, release, cutoff, filter_type = NWAS_V2_INSTRUMENT.unpack_from(payload, offset)
        offset += NWAS_V2_INSTRUMENT.size
        if (waveform not in WAVEFORM_NAMES or filter_type != 0 or gain_milli > 1000
                or not -1000 <= pan_milli <= 1000 or sustain > 1000
                or (not scalable and max(attack, decay, release) > MAX_SONG_TICKS) or not 20 <= cutoff <= 96000):
            raise ValueError("invalid NWAS v2 instrument")
        instruments.append({
            "waveform": WAVEFORM_NAMES[waveform], "seed": seed,
            "gain_milli": gain_milli, "pan_milli": pan_milli,
            "attack_ticks": attack, "decay_ticks": decay,
            "sustain_milli": sustain, "release_ticks": release,
            "cutoff_hz": cutoff, "filter_type": "one_pole_lowpass",
        })
    notes = []
    previous = 0
    for _ in range(note_count):
        if offset + note_layout.size > len(payload):
            raise ValueError("truncated NWAS v2 note")
        tick, length, frequency, velocity_milli, instrument, bus, *reserved = note_layout.unpack_from(payload, offset)
        offset += note_layout.size
        if (tick < previous or tick >= duration or not 0 < length <= duration - tick
                or not 0 < frequency <= 20_000_000 or velocity_milli > 8000
                or instrument >= instrument_count or bus >= buses or any(reserved)):
            raise ValueError("invalid NWAS v2 note")
        previous = tick
        notes.append({
            "tick": tick, "duration": length, "frequency_millihz": frequency,
            "velocity_milli": velocity_milli, "instrument": instrument,
            "bus": BUS_NAMES.get(bus, f"bus:{bus}"),
        })
    automation = []
    seen_buses = set()
    for _ in range(automation_count):
        if offset + NWAS_V2_AUTOMATION_HEADER.size > len(payload):
            raise ValueError("truncated NWAS v2 automation")
        if scalable:
            bus, key_count = NWAS_V3_CURVE.unpack_from(payload, offset)
            padding = False
        else:
            bus, reserved_a, reserved_b, key_count = NWAS_V2_AUTOMATION_HEADER.unpack_from(payload, offset)
            padding = reserved_a or reserved_b or key_count > MAX_NWAS_AUTOMATION_KEYS
        offset += 8
        if (bus >= buses or bus in seen_buses or padding or
                (scalable and automation and bus <= previous_bus) or
                key_count * key_layout.size > len(payload) - offset):
            raise ValueError("invalid NWAS automation")
        previous_bus = bus
        seen_buses.add(bus)
        keys = []
        previous_key = 0
        for _ in range(key_count):
            if offset + key_layout.size > len(payload):
                raise ValueError("truncated NWAS v2 automation key")
            tick, value_milli, *reserved = key_layout.unpack_from(payload, offset)
            offset += key_layout.size
            if any(reserved) or tick < previous_key or tick > duration or value_milli > 8000:
                raise ValueError("invalid NWAS v2 automation key")
            previous_key = tick
            keys.append({"tick": tick, "value_milli": value_milli})
        automation.append({"bus": BUS_NAMES.get(bus, f"bus:{bus}"), "keys": keys})
    if offset != len(payload):
        raise ValueError("NWAS v2 payload has trailing bytes")
    return {
        "version": version,
        "duration_ticks": duration,
        "instruments": instruments,
        "notes": notes,
        "automation": automation,
    }

def decode_song(payload):
    """Decode legacy scores or validate a procedural trajectory (NWAS v4)."""
    if not isinstance(payload, bytes) or len(payload) < 8 or payload[:4] != NWAS_MAGIC:
        raise ValueError("truncated NWAS payload")
    version = struct.unpack_from("<I", payload, 4)[0]
    if version == 1:
        return _decode_v1(payload)
    if version in (NWAS_V2_VERSION, NWAS_V3_VERSION):
        return decode_v2(payload, scalable=version == NWAS_V3_VERSION)
    if version == 4:
        import audio_trajectory
        return audio_trajectory.inspect_nwas(payload)
    raise ValueError("unsupported NWAS version")

def peak_voices(song):
    """Exact polyphony on the authoritative 48 kHz timeline (half-open notes)."""
    if song["version"] == 4:
        return song["peak_voices"]
    ends = []
    peak = 0
    for note in song["notes"]:
        while ends and ends[0] <= note["tick"]:
            heapq.heappop(ends)
        heapq.heappush(ends, note["tick"] + note["duration"])
        peak = max(peak, len(ends))
    return peak


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("song", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_bytes(compile_song(json.loads(args.song.read_text(encoding="utf-8"))))

if __name__ == "__main__":
    main()
