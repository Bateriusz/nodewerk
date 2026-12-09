"""NW-51 D3.1: inert, verifier-local diagnostic status model; no real lease."""

from dataclasses import dataclass, fields
from enum import Enum
import json
import re
from threading import Lock


FORMAT = "nw51-diagnostic-status.v1"
MAX_BYTES = 4096


class Status(Enum):
    ADMITTED = "ADMITTED"
    REFUSED = "REFUSED"
    CONSUMED = "CONSUMED"


@dataclass(frozen=True, slots=True)
class ExpectedPilot:
    """Independent synthetic expectations; never construct from a submission."""

    source: str
    tree: str
    inputs_sha256: str
    candidate_sha256: str
    manifest_sha256: str
    toolchain_sha256: str
    helper_sha256: str
    helper_config_sha256: str
    film_config_sha256: str
    lineage_token: str
    operation_token: str

    def record(self):
        origin = {}
        for seed in fields(ExpectedPilot):
            name = seed.name
            value = getattr(self, name)
            size = 40 if name in ("source", "tree") else 64
            if type(value) is not str or re.fullmatch(r"[0-9a-f]{%d}" % size, value) is None:
                raise ValueError(f"invalid expected identity: {name}")
            origin[name] = value
        if origin["helper_config_sha256"] == origin["film_config_sha256"]:
            raise ValueError("helper and film must have distinct configurations")

        def role(audio, configuration):
            return {
                "configuration_sha256": configuration,
                "flags": {"NW_BUILD_AUDIO": audio, "NW_ENFORCE_PINNED_TOOLCHAIN": "ON"},
            }

        return {
            "format": FORMAT,
            "repository": "Bateriusz/nodewerk",
            "scope": "chromatic-transit-diagnostic-only",
            "profile": "1080p",
            "operation": "model-helper-then-film",
            "origin": origin,
            "roles": {"helper": role("OFF", origin["helper_config_sha256"]),
                      "film": role("ON", origin["film_config_sha256"])},
        }


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate receipt key")
        result[key] = value
    return result


class PilotVerifier:
    """One local grant. No launch, callback, IPC, or state-reset operation."""

    def __init__(self, expected: ExpectedPilot):
        if type(expected) is not ExpectedPilot:
            raise ValueError("independent pilot expectation required")
        self._expected = expected.record()
        self._lock = Lock()
        self._consumed = False

    def redeem(self, submitted: bytes) -> Status:
        if type(submitted) is not bytes or not 0 < len(submitted) <= MAX_BYTES:
            return Status.REFUSED
        with self._lock:
            try:
                record = json.loads(submitted.decode("utf-8"), object_pairs_hook=_unique_pairs)
            except (ValueError, RecursionError):
                return Status.REFUSED
            # The entire expected wire record contains only dicts and strings
            # as values, so numeric/bool coercion cannot equal any leaf.
            if record != self._expected:
                return Status.REFUSED
            if self._consumed:
                return Status.CONSUMED
            self._consumed = True
            return Status.ADMITTED
