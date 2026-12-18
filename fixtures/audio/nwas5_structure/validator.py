"""Fixture-only structural oracle for the NWAS5 held-cutoff design.

Not a product reader. This checks wire structure, not audio-resource
admission, synthesis, playback or eligibility for package publication.
"""

from struct import Struct

HEADER = Struct("<4sIQ6I")
INSTRUMENT = Struct("<IIIiIIIIII")
NOTE = Struct("<Q5I")
GAIN_CURVE = Struct("<II")
KEY = Struct("<QI")
LANE = Struct("<III")
MAX_TICK = (1 << 53) - 1


def valid_fixture(payload: bytes, *, max_bytes: int) -> bool:
    """Reject before scanning a payload outside the caller's byte limit.

    Traverse wire rows without creating collections sized by wire counts.
    Empty, malformed, unowned and incomplete cutoff tails fail closed.
    """
    if (type(payload) is not bytes or type(max_bytes) is not int
            or not HEADER.size <= len(payload) <= max_bytes):
        return False
    (magic, version, duration, notes, instruments, curves,
     buses, lanes, keys) = HEADER.unpack_from(payload)
    if (magic != b"NWAS" or version != 5 or not 0 < duration <= MAX_TICK
            or not notes or not instruments or not buses or curves > buses
            or not 0 < lanes <= instruments or keys < lanes):
        return False

    # Locate the fixed-size tail before walking variable-length gain rows.
    # Each multiplication follows a remaining-bytes division check.
    remaining = len(payload) - HEADER.size
    if keys > remaining // KEY.size:
        return False
    key_start = len(payload) - keys * KEY.size
    if lanes > (key_start - HEADER.size) // LANE.size:
        return False
    lane_start = key_start - lanes * LANE.size
    pos = HEADER.size
    if instruments > (lane_start - pos) // INSTRUMENT.size:
        return False
    for _ in range(instruments):
        (waveform, _seed, gain, pan, _attack, _decay, sustain,
         _release, hz, mode) = INSTRUMENT.unpack_from(payload, pos)
        if (waveform > 4 or gain > 1000 or not -1000 <= pan <= 1000
                or sustain > 1000 or not 20 <= hz <= 96_000 or mode != 0):
            return False
        pos += INSTRUMENT.size
    if notes > (lane_start - pos) // NOTE.size:
        return False
    previous_tick = 0
    for _ in range(notes):
        tick, length, frequency, gain, owner, bus = NOTE.unpack_from(payload, pos)
        if (not previous_tick <= tick < duration or not 0 < length <= duration - tick
                or not 0 < frequency <= 20_000_000 or gain > 8000
                or owner >= instruments or bus >= buses):
            return False
        previous_tick = tick
        pos += NOTE.size
    if curves > (lane_start - pos) // GAIN_CURVE.size:
        return False
    previous_bus = -1
    for _ in range(curves):
        if lane_start - pos < GAIN_CURVE.size:
            return False
        bus, count = GAIN_CURVE.unpack_from(payload, pos)
        pos += GAIN_CURVE.size
        if not previous_bus < bus < buses or count > (lane_start - pos) // KEY.size:
            return False
        previous_bus = bus
        previous_tick = 0
        for _ in range(count):
            tick, gain = KEY.unpack_from(payload, pos)
            if not previous_tick <= tick <= duration or gain > 8000:
                return False
            previous_tick = tick
            pos += KEY.size
    if pos != lane_start:
        return False

    previous_owner = -1
    first_unowned = 0
    for _ in range(lanes):
        owner, first, count = LANE.unpack_from(payload, pos)
        if (not previous_owner < owner < instruments or first != first_unowned
                or not 0 < count <= keys - first_unowned):
            return False
        previous_owner = owner
        previous_tick = -1
        for index in range(first, first + count):
            tick, hz = KEY.unpack_from(payload, key_start + index * KEY.size)
            if not previous_tick < tick < duration or not 20 <= hz <= 96_000:
                return False
            previous_tick = tick
        first_unowned += count
        pos += LANE.size
    return first_unowned == keys
