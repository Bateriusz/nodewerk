"""Portable validation of synthetic NW-11 E0 receipts. No device or child is run."""

from dataclasses import asdict, dataclass
import json
import re

FORMAT = "nw11-warp-scout.v1"
CAPABLE = "SCOUT_CAPABLE"
ABSENT = "SCOUT_QUERIED_ABSENT"
INDETERMINATE = "SCOUT_INDETERMINATE"
MAX_BYTES = 4096
MAX_ADAPTERS = 16


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _closed(obj, *keys):
    _require(type(obj) is dict and obj.keys() == set(keys), "unexpected receipt fields")


def _int(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def _hex(value, size):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{%d}" % size, value) is not None


@dataclass(frozen=True)
class ExpectedScout:
    """The caller supplies independently obtained identity, not receipt fields."""

    repository: str
    source: str
    tree: str
    plan_sha256: str
    job: int
    run: int
    attempt: int
    scout_pe_sha256: str

    def fields(self):
        _require(
            self.repository == "Bateriusz/nodewerk"
            and _hex(self.source, 40) and _hex(self.tree, 40)
            and _hex(self.plan_sha256, 64) and _hex(self.scout_pe_sha256, 64)
            and all(_int(i, 1, (1 << 64) - 1) for i in (self.job, self.run, self.attempt)),
            "invalid expected scout identity",
        )
        return asdict(self)


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def _no_float(_):
    raise ValueError("floating-point JSON value is not permitted")


def _luid(value):
    return (type(value) is str and re.fullmatch(r"[0-9a-f]{8}:[0-9a-f]{8}", value)
            and value != "00000000:00000000")


def _adapter(row):
    _closed(row, "luid", "software", "vendor_id", "device_id")
    _require(_luid(row["luid"]) and type(row["software"]) is bool
             and _int(row["vendor_id"], 0, 0xffffffff)
             and _int(row["device_id"], 0, 0xffffffff), "invalid adapter descriptor")
    return row


def _query(row, values):
    """Missing/failed queries have no value; a successful query has a known enum."""
    if row is None:
        return None
    _closed(row, "hr", "value")
    hr, value = row["hr"], row["value"]
    _require(_int(hr, 0, 0xffffffff), "invalid query HRESULT")
    if hr & 0x80000000:
        _require(value is None, "failed query has a fabricated value")
        return None
    _require(hr == 0 and type(value) is int and value in values,
             "query must return S_OK with a known value")
    return value


def inspect_receipt(receipt: bytes, *, expected: ExpectedScout) -> dict[str, str]:
    """Return scout-only outcomes. This does not authenticate the supplied identity."""
    _require(type(receipt) is bytes and 0 < len(receipt) <= MAX_BYTES, "invalid receipt size/type")
    try:
        doc = json.loads(receipt.decode("utf-8"), object_pairs_hook=_pairs,
                         parse_float=_no_float, parse_constant=_no_float)
    except RecursionError as exc:
        raise ValueError("receipt nesting exceeds decoder limits") from exc
    _closed(doc, "format", "origin", "warp", "adapters", "device", "queries", "outcomes")
    _require(type(expected) is ExpectedScout, "missing independent scout identity")
    origin = expected.fields()
    _closed(doc["origin"], *origin)
    _require(doc["format"] == FORMAT and all(
        type(doc["origin"][k]) is type(v) and doc["origin"][k] == v for k, v in origin.items()
    ), "foreign scout origin or format")

    warp, adapters = _adapter(doc["warp"]), doc["adapters"]
    _require(warp["software"], "WARP descriptor is not software")
    _require(type(adapters) is list and 0 < len(adapters) <= MAX_ADAPTERS, "invalid adapter count")
    rows = [_adapter(row) for row in adapters]
    _require(len({row["luid"] for row in rows}) == len(rows), "duplicate enumerated LUID")
    _require([row for row in rows if row["luid"] == warp["luid"]] == [warp],
             "WARP does not bind to one matching enumerated software adapter")

    device, queries = doc["device"], doc["queries"]
    _closed(device, "fl12_create_hr", "luid")
    _closed(queries, "shader_model", "mesh_tier", "ray_tier")
    hr = device["fl12_create_hr"]
    _require(hr is None or _int(hr, 0, 0xffffffff), "invalid FL12.0 creation HRESULT")
    if hr == 0:
        _require(device["luid"] == warp["luid"], "created device LUID differs from WARP")
    else:
        _require((hr is None or hr & 0x80000000) and device["luid"] is None
                 and all(row is None for row in queries.values()),
                 "no created FL12.0 device for submitted observations")

    # Exact request is SM 6.5; tiers are the closed scout protocol's D3D12 enum values.
    sm = _query(queries["shader_model"], (0x51, *range(0x60, 0x66)))
    mesh = _query(queries["mesh_tier"], (0, 10))
    ray = _query(queries["ray_tier"], (0, 10, 11, 12))

    def classify(tier, floor):
        if sm is None or tier is None:
            return INDETERMINATE
        return CAPABLE if sm == 0x65 and tier >= floor else ABSENT

    derived = {"mesh": classify(mesh, 10), "ray": classify(ray, 11)}
    _require(doc["outcomes"] == derived, "submitted outcome contradicts scout observations")
    return derived
