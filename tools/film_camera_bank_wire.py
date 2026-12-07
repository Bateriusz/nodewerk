"""Isolated binary BKN1 codec. It does not activate NFS1 version 5.

The complete core, schedule, raster and numeric admission remain the
responsibility of the eventual full NWP reader; a well-formed tail is not a
license to execute its input. Production package validators do not call this
module yet.
"""

from collections.abc import Mapping
import struct

from film_camera_bank import BankKey, BankTrack, CameraBankError


NFS_MAGIC = 0x3153464E
NFS_HEADER_BYTES = 120
NFS_CORE_VERSION = 1
BANK_VERSION = 5
BANK_MAGIC = 0x314E4B42
WORD = struct.Struct("<I")
DIRECTORY = struct.Struct("<4I")
TRACK = struct.Struct("<3I")
KEY = struct.Struct("<2I")
SHOT_BYTES = 84
WINDOW_BYTES = 8
_MAX_U32 = 0xFFFFFFFF
_PARTICLE_COUNT_OFFSETS = (60, 68, 108, 116)


def _bytes(data):
    if not isinstance(data,(bytes,bytearray,memoryview)):
        raise CameraBankError("camera bank requires an NFS byte buffer")
    try:
        return memoryview(data).cast("B")
    except (TypeError, ValueError) as error:
        raise CameraBankError("camera bank requires a contiguous NFS byte buffer") from error


def _word(data, at):
    return WORD.unpack_from(data,at)[0]


def _core(data,version):
    if (len(data)<NFS_HEADER_BYTES or len(data)>_MAX_U32 or
            _word(data,0)!=NFS_MAGIC or _word(data,4)!=version):
        raise CameraBankError("camera bank requires the expected NFS version and extent")
    if any(_word(data,pos) for pos in _PARTICLE_COUNT_OFFSETS):
        raise CameraBankError("camera bank core must have no particle tables")
    core_end = _word(data,112) + 4*_word(data,116)
    shot_base, shot_count = _word(data,80), _word(data,84)
    window_base, window_count = _word(data,72), _word(data,76)
    # Anchor the selected interval in the actual stock SHOT span, not a
    # tail-supplied duplicate interval or a free pointer into other words.
    shot_end = shot_base + SHOT_BYTES*shot_count
    if not (NFS_HEADER_BYTES <= window_base <= shot_base < shot_end <= core_end <= len(data) and
            core_end % WORD.size == 0 and shot_base % WORD.size == 0 and
            shot_base == window_base + WINDOW_BYTES*window_count and shot_end == _word(data,88)):
        raise CameraBankError("camera bank core has no bounded stock shot span")
    return core_end,shot_base,shot_count


def _shot_interval(data,shot_base,index):
    return KEY.unpack_from(data,shot_base+index*SHOT_BYTES)


def encode_tail(v1_core,tracks):
    """Emit only the canonical tail for a validated ordinary v1 core.

    The caller must pass the entire particle-free v1 core and a nonempty
    mapping of real stock shot indices to canonical controls. This routine
    does not modify the core, enable v5 or publish a complete NFS table.
    """
    data = _bytes(v1_core)
    end,shot_base,shot_count = _core(data,NFS_CORE_VERSION)
    if end != len(data):
        raise CameraBankError("camera bank v1 input cannot already contain a tail")
    if not isinstance(tracks,Mapping) or not tracks:
        raise CameraBankError("camera bank tail requires at least one typed shot track")
    if any(type(idx) is not int or not 0 <= idx < shot_count for idx in tracks):
        raise CameraBankError("camera bank track references an absent stock shot")
    ordered = tuple(sorted(tracks.items()))
    if any(type(track) is not BankTrack or
           (track.start_tick,track.end_tick)!=_shot_interval(data,shot_base,idx)
           for idx,track in ordered):
        raise CameraBankError("camera bank track must anchor the actual stock shot")
    nkeys = sum(len(track.keys) for _,track in ordered)
    total = DIRECTORY.size+len(ordered)*TRACK.size+nkeys*KEY.size
    if total+end > _MAX_U32:
        raise CameraBankError("camera bank tail exceeds the NFS address space")
    result = bytearray(DIRECTORY.pack(BANK_MAGIC,len(ordered),nkeys,0))
    next_key = 0
    for idx,track in ordered:
        result.extend(TRACK.pack(idx,next_key,len(track.keys)))
        next_key += len(track.keys)
    for _,track in ordered:
        for key in track.keys:
            result.extend(KEY.pack(key.tick,key.phase))
    return bytes(result)


def decode_bank(scene):
    """Read an isolated raw v5 view; backing bytes must be stable during parsing."""
    data = _bytes(scene)
    core_end,shot_base,shot_count = _core(data,BANK_VERSION)
    if len(data)-core_end < DIRECTORY.size:
        raise CameraBankError("truncated camera bank tail directory")
    magic,ntracks,nkeys,reserved = DIRECTORY.unpack_from(data,core_end)
    track_base = core_end+DIRECTORY.size
    key_base = track_base+ntracks*TRACK.size
    if (magic!=BANK_MAGIC or reserved!=0 or not 0<ntracks<=shot_count or
            nkeys<2*ntracks or key_base+nkeys*KEY.size!=len(data)):
        raise CameraBankError("camera bank tail directory counts or extent are not canonical")
    tracks = {}
    next_key = 0
    previous_shot = -1
    for i in range(ntracks):
        shot,first,count = TRACK.unpack_from(data,track_base+i*TRACK.size)
        if not (previous_shot<shot<shot_count and first==next_key and 2<=count<=nkeys-first):
            raise CameraBankError("camera bank track/key ownership is not canonical")
        start,end = _shot_interval(data,shot_base,shot)
        keys = tuple(BankKey(*KEY.unpack_from(data,key_base+j*KEY.size)) for j in range(first,first+count))
        tracks[shot] = BankTrack(start,end,keys)
        previous_shot = shot
        next_key += count
    if next_key != nkeys:
        raise CameraBankError("camera bank key ownership is incomplete")
    return tracks
