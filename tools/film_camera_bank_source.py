"""Decode opt-in nw13.scene bank declarations without activating rendering.

Retain the original version and authored scene. The stock compiler continues
to reject v2; a caller must explicitly bind it to a typed bank-aware scene.
"""

from copy import deepcopy
from dataclasses import dataclass, field
import json

from film_camera_bank import BankTrack, CameraBankError, MAX_CAMERA_TICK


_KEY = "bank_track"
_FORMAT = "nw13.scene"
_BANK_VERSION = 2


@dataclass(frozen=True)
class AuthoredBank:
    shot_id: str
    track: BankTrack


@dataclass(frozen=True)
class SceneSource:
    _document: dict = field(repr=False)
    banks: tuple[AuthoredBank, ...]

    @property
    def document(self):
        # Do not let a normal authoring transform replace a decoded bank key
        # behind the typed declaration. Preserve the legacy mutable document.
        return deepcopy(self._document) if self.banks else self._document

    def bind(self, scene):
        """Bind declarations to the stock scene's sorted shot ordinals.

        This does not select a camera, validate an execution mode, or certify
        its basis. Do not bind a derived flat substitute for the v2 document.
        """
        if not self.banks:
            return {}
        if scene.source != self._document:
            raise CameraBankError("camera bank typed scene must retain its authored source")
        declarations = {row.shot_id: row.track for row in self.banks}
        bound = {}
        for index, shot in enumerate(scene.shots):
            if shot.id not in declarations:
                continue
            track = declarations.pop(shot.id)
            if (shot.start_tick, shot.end_tick) != (track.start_tick, track.end_tick):
                raise CameraBankError(f"camera bank shot {shot.id!r} does not match its typed interval")
            bound[index] = track
        if declarations:
            raise CameraBankError("camera bank declaration does not bind a typed shot")
        return bound


def read(raw):
    """Read raw scene JSON; ordinary no-bank data keeps stock JSON semantics.

    Only an attempted bank opt-in makes duplicate source properties invalid.
    Detect attempts on the raw input so duplicate versions/cameras/keys cannot
    erase them before the existing last-value-wins JSON decoder sees them.
    """
    bank_members = 0
    first_duplicate = None
    latest_has_v2 = False

    def pairs(items):
        nonlocal bank_members, first_duplicate, latest_has_v2
        value = {}
        latest_has_v2 = False
        for key, member in items:
            if key == _KEY:
                bank_members += 1
            if key == "version" and member == _BANK_VERSION:
                latest_has_v2 = True
            if key in value and first_duplicate is None:
                first_duplicate = key
            value[key] = member
        return value

    document = json.loads(raw, object_pairs_hook=pairs)
    if not isinstance(document, dict):
        raise CameraBankError("scene source must be a JSON object")
    # JSON's last object callback is necessarily the top-level object.
    if not latest_has_v2 and not bank_members:
        return SceneSource(document, ())

    if first_duplicate is not None:
        raise CameraBankError(f"camera bank source has duplicate JSON field {first_duplicate!r}")
    if (document.get("format") != _FORMAT or type(document.get("version")) is not int
            or document["version"] != _BANK_VERSION):
        raise CameraBankError("camera bank requires explicit nw13.scene version 2")

    duration = document.get("duration_ticks")
    if type(duration) is not int or not 1 <= duration <= MAX_CAMERA_TICK:
        raise CameraBankError("camera bank requires a bounded scene duration_ticks")
    rows = []
    identifiers = set()
    cameras = document.get("cameras")
    if not isinstance(cameras, list):
        raise CameraBankError("camera bank source cameras must be an array")
    for camera in cameras:
        if not isinstance(camera, dict) or not isinstance(camera.get("shots", []), list):
            raise CameraBankError("camera bank source shots must be an array")
        for shot in camera.get("shots", []):
            if not isinstance(shot, dict):
                raise CameraBankError("camera bank source shot must be an object")
            name = shot.get("id")
            if not isinstance(name, str) or not name or name in identifiers:
                raise CameraBankError("camera bank source shot identifiers must be unique nonempty strings")
            identifiers.add(name)
            if _KEY not in shot:
                continue
            start, end = shot.get("start_tick", 0), shot.get("end_tick", duration)
            if type(start) is not int or type(end) is not int or not 0 <= start < end <= duration:
                raise CameraBankError(f"camera bank shot {name!r} interval is invalid")
            try:
                track = BankTrack.from_authored(shot[_KEY], start, end)
            except CameraBankError as error:
                raise CameraBankError(f"camera bank shot {name!r}: {error}") from error
            rows.append(AuthoredBank(name, track))
    if bank_members != len(rows):
        raise CameraBankError("camera bank track is only allowed directly on an authored shot")
    if not rows:
        raise CameraBankError("nw13.scene version 2 requires at least one camera bank track")
    return SceneSource(document, tuple(rows))
