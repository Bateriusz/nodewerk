"""Private, headless FX9 source graph. Not a compiler, renderer, or cache input."""
from contextlib import contextmanager
import ctypes
from dataclasses import dataclass
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import stat
import struct
import sys
from types import MappingProxyType
from uuid import uuid4

HEADER = b"nwfx9-depth-study 1\n"  # Mirrored family prefix by the separate CAT owner.
SCOPE = "nw413.candytron.fx9.depth-study"
SOURCE_LIMIT = 4096
LAYOUT_LIMIT = 4096
TICK_RATE, START, END = 48000, 3914912, 4014455
DURATION = END - START
ORDINAL = 2
VERTICES = (42, 45, 31)
OWNERS = (1, 1, 1)
VB_ROWS, VB_STRIDE, IB_COUNT = 642, 32, 3840
CHART_BYTES = VB_ROWS * 16
ORIGINS = ((-5505024, 4456448, -4325376), (-262144, 3014656, -65536))
IB_SHA = "c02997866549f8b8c3d55223431383038d3c07e6190663429ee045183f5e964b"
ASSETS = (
    ("original-stock-vb-f32le.bin", 20544,
     "bfbdad668b5cd82f4a9209442f26e8fa17e607eaa1de2f4c964b30471282c501"),
    ("chart-and-indices.bin", 25632,
     "378f2bf7afadb8b1f8274de5b2f0ef404be24ea7481e11b176747552f7667a69"),
    ("canonical-q16.bin", 7704,
     "6f98dcaa81dee41cbd9365361709d4961e921979f6823ffc4340c7bffbc2f597"),
)
CAMERA = b'{"aspect":[4,3],"center":[0,0],"clock":[48000,3914912,4014455,0,99543,800,1],"euler_q16":[-26353,864512,0],"eye_q16":[-1408,50242,-40569],"internal":[1024,1024],"projection":["3f800000","3faa9fbe","3d000000","42800000","3f801002","3d001002"],"reference_fhd":[240,0,1440,1080],"reflection":[-1,1,1],"scale_power":-2,"scissor":[0,0,1024,1024],"view_matrix":[["bf4f99ea","3e6a7e7c","bf09d81c"],["00000000","3f6b948c","3ec8610b"],["bf15cad4","bea27ef1","3f3f0ac0"]],"viewport":["00000000","00000000","44800000","44800000","00000000","3f800000"]}'
DEFAULT_LAYOUT = MappingProxyType({"mesh": (-272, -80), "camera": (-272, 80), "inspect": (0, 0)})


class StudyError(ValueError):
    """Refused before use of an unsupported source, owner or consumer."""


def _need(condition, reason):
    if not condition:
        raise StudyError(reason)


@dataclass(frozen=True, slots=True)
class _Node:
    node_id: str
    operator_id: str
    version: tuple
    inputs: MappingProxyType
    outputs: MappingProxyType


NODES = MappingProxyType({n.node_id: n for n in (
    _Node("mesh", "nw.study.fx9.mesh", (1, 0, 0), MappingProxyType({}),
          MappingProxyType({"geometry": "immutable-stock-fx9-mesh"})),
    _Node("camera", "nw.study.fx9.camera", (1, 0, 0), MappingProxyType({}),
          MappingProxyType({"camera": "fixed-source-viewport"})),
    _Node("inspect", "nw.study.fx9.depth", (1, 0, 0),
          MappingProxyType({"camera": ("camera", "camera"), "geometry": ("mesh", "geometry")}),
          MappingProxyType({"witness": "cpu-triangle-depth"})),
)})


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode("ascii")


def _make_semantics():
    bindings = {
        "mesh": {"stock_sha256": ASSETS[0][2], "chart_and_index_sha256": ASSETS[1][2],
                 "q16_sha256": ASSETS[2][2], "index_sha256": IB_SHA,
                 "vertex_count": VB_ROWS, "vertex_stride": VB_STRIDE, "index_count": IB_COUNT},
        "camera": json.loads(CAMERA),
        "inspect": {"triangle_ordinal": ORDINAL, "ordered_vertices": VERTICES, "chart_owners": OWNERS},
    }
    return _canonical({"scope": SCOPE, "version": 1, "root": "inspect", "nodes": [
        {"id": n.node_id, "operator": n.operator_id, "version": n.version,
         "inputs": dict(n.inputs), "outputs": dict(n.outputs), "bindings": bindings[n.node_id]}
        for n in NODES.values()
    ]})


_SEMANTICS = _make_semantics()
# Deliberately not an NW-02 or interoperable production identity.
EDITOR_ID = "nw08-fx9-editor-v1:" + sha256(HEADER + _SEMANTICS).hexdigest()


def check_xy(x, y):
    _need(all(type(n) is int and -LAYOUT_LIMIT <= n <= LAYOUT_LIMIT for n in (x, y)),
          "FX9 layout requires bounded integer coordinates")
    return x, y


def encode(layout):
    _need(set(layout) == set(NODES), "FX9 layout requires exactly the three typed nodes")
    obj = json.loads(_SEMANTICS)
    obj["layout"] = {name: check_xy(*layout[name]) for name in NODES}
    raw = HEADER + _canonical(obj) + b"\n"
    _need(len(raw) <= SOURCE_LIMIT, "FX9 source extent")
    return raw


def _single_member_set(pairs):
    out = {}
    for key, value in pairs:
        _need(key not in out, "duplicate FX9 source key")
        out[key] = value
    return out


def _json_int(text):
    _need(len(text) <= 10, "FX9 source integer width")
    return int(text)


def _invalid_numeric(_text):
    raise StudyError("FX9 source allows only integer numeric tokens")


def parse(raw):
    _need(type(raw) is bytes and len(HEADER) < len(raw) <= SOURCE_LIMIT and raw.startswith(HEADER),
          "wrong explicit FX9 source header or extent")
    try:
        # ASCII is the canonical UTF-8 subset of this fixed grammar.
        obj = json.loads(raw[len(HEADER):].decode("ascii"),
                         object_pairs_hook=_single_member_set, parse_int=_json_int,
                         parse_float=_invalid_numeric, parse_constant=_invalid_numeric)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise StudyError("invalid bounded FX9 source JSON") from exc
    _need(type(obj) is dict and "layout" in obj, "wrong FX9 graph schema")
    layout = obj.pop("layout")
    _need(type(layout) is dict and set(layout) == set(NODES), "wrong FX9 node layout ownership")
    for name in NODES:
        xy = layout[name]
        _need(type(xy) is list and len(xy) == 2, "wrong FX9 node layout shape")
        layout[name] = check_xy(*xy)
    # Byte comparison prevents bool/int equality, preserving exact authority,
    # typed node/port roles, layout and one canonical representation.
    _need(_canonical(obj) == _SEMANTICS and encode(layout) == raw,
          "unknown or noncanonical FX9 graph, owner, camera or operator")
    return layout


def _path_parts(path):
    raw = os.fspath(path)
    _need(type(raw) is str and raw and "\x00" not in raw and not raw.startswith("//")
          and ".." not in raw.split("/"), "invalid FX9 file or directory path")
    absolute = Path(raw).absolute()
    _need(absolute.anchor == "/" and len(absolute.parts) <= 64
          and len(os.fsencode(absolute)) <= 4096, "FX9 path outside bounded local form")
    return absolute


def _metadata_flags():
    # The audited fd-reopen path below is Linux procfs, not a generic POSIX
    # pathname fallback. Unsupported hosts cannot start a data open.
    _need(sys.platform == "linux" and ctypes.sizeof(ctypes.c_long) == 8 and
          all(hasattr(os, n) for n in ("O_PATH", "O_DIRECTORY", "O_NOFOLLOW", "O_CLOEXEC")),
          "protected FX9 metadata-only capture is unavailable on this host")
    return os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC


@contextmanager
def _directory(path):
    flags = _metadata_flags() | os.O_DIRECTORY
    fd = os.open("/", flags)
    try:
        for component in path.parts[1:]:
            next_fd = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        yield fd
    finally:
        os.close(fd)


def _file_id(meta):
    return (meta.st_dev, meta.st_ino, meta.st_mode, meta.st_nlink, meta.st_size,
            meta.st_mtime_ns, meta.st_ctime_ns)


def _require_procfs(fd):
    # Linux 64-bit struct statfs starts with long f_type. Use a zeroed,
    # aligned buffer larger than that ABI's structure, read only f_type.
    fstatfs = getattr(ctypes.CDLL(None, use_errno=True), "fstatfs", None)
    _need(fstatfs is not None, "unable to authenticate Linux procfs")
    fstatfs.argtypes = (ctypes.c_int, ctypes.c_void_p)
    fstatfs.restype = ctypes.c_int
    statfs = (ctypes.c_long * 32)()
    _need(fstatfs(fd, ctypes.byref(statfs)) == 0 and statfs[0] == 0x9FA0,
          "unable to authenticate Linux procfs")


def _open_pinned_regular(metadata_fd):
    # Only the kernel procfs magic link is followed, and only in this
    # process's fd table. Reopening the user-supplied name is forbidden.
    flags = _metadata_flags() | os.O_DIRECTORY
    proc = os.open("/proc", flags)
    try:
        _require_procfs(proc)
        pid = os.readlink("self", dir_fd=proc)
        _need(pid == str(os.getpid()), "FX9 procfs is not the current pid namespace")
        proc_pid = os.open(pid, flags, dir_fd=proc)
        try:
            proc_fds = os.open("fd", flags, dir_fd=proc_pid)
            try:
                _require_procfs(proc_fds)
                return os.open(str(metadata_fd), os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=proc_fds)
            finally:
                os.close(proc_fds)
        finally:
            os.close(proc_pid)
    finally:
        os.close(proc)


def _read(fd, name, cap, exact=None):
    # Metadata-only lookup is crucial: a direct O_RDONLY open would already
    # activate a device/file implementation before fstat could reject it.
    metadata = os.open(name, _metadata_flags(), dir_fd=fd)
    try:
        before = os.fstat(metadata)
        _need(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
              and 0 < before.st_size <= cap
              and (exact is None or before.st_size == exact),
              "FX9 source or evidence member is not an exclusive bounded regular file")
        leaf = _open_pinned_regular(metadata)
        try:
            _need(_file_id(os.fstat(leaf)) == _file_id(before),
                  "FX9 reopened data handle is not the classified regular file")
            with os.fdopen(leaf, "rb", closefd=False) as reader:
                raw = reader.read(cap + 1)
            _need(len(raw) == before.st_size and _file_id(os.fstat(leaf)) == _file_id(before),
                  "FX9 source or evidence changed during capture")
            return raw
        finally:
            os.close(leaf)
    finally:
        os.close(metadata)


@dataclass(frozen=True, slots=True)
class _Capture:
    vertex: bytes
    chart_and_index: bytes
    q16: bytes


def open_source(graph_path, evidence_directory, *, saved_raw_sha=None):
    # Open a source-selected fd once, then parse fully before even accessing
    # the explicit evidence owner directory. No path is taken from source data.
    try:
        source = _path_parts(graph_path)
        _need(bool(source.name), "FX9 source requires a file")
        with _directory(source.parent) as fd:
            raw = _read(fd, source.name, SOURCE_LIMIT)
        raw_sha = sha256(raw).hexdigest()
        _need(saved_raw_sha is None or raw_sha == saved_raw_sha,
              "FX9 saved bytes changed before reopen")
        layout = parse(raw)
        with _directory(_path_parts(evidence_directory)) as fd:
            assets = []
            for name, count, digest in ASSETS:
                blob = _read(fd, name, count, exact=count)
                _need(sha256(blob).hexdigest() == digest, "FX9 evidence owner digest mismatch: " + name)
                assets.append(blob)
    except (OSError, UnicodeError) as exc:
        raise StudyError("unable to capture protected FX9 source/evidence") from exc
    snapshot = _Capture(*assets)
    _need(sha256(memoryview(snapshot.chart_and_index)[CHART_BYTES:]).hexdigest() == IB_SHA,
          "FX9 original index lane changed")
    return source, layout, snapshot, raw_sha


def save_source(path, layout, *, protected_directory):
    try:
        destination = _path_parts(path)
        _need(destination.suffix == ".nwfx9" and destination.name and
              not destination.is_relative_to(protected_directory),
              "FX9 Save As requires a new .nwfx9 source outside frozen fixtures")
        raw = encode(layout)
        parse(raw)
        with _directory(destination.parent) as fd:
            owner = os.fstat(fd)
            _need(owner.st_uid == os.geteuid() and not owner.st_mode & 0o022,
                  "FX9 Save As requires a directory writable only by its owner")
            try:
                os.stat(destination.name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise StudyError("FX9 Save As refuses existing destination")
            temp = ".nw08-fx9-" + uuid4().hex
            handle = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC,
                             0o600, dir_fd=fd)
            try:
                with os.fdopen(handle, "wb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                # No replace: a concurrent regular file or symlink wins safely.
                os.link(temp, destination.name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            finally:
                os.unlink(temp, dir_fd=fd)
        return destination, sha256(raw).hexdigest()
    except (OSError, UnicodeError) as exc:
        raise StudyError("unable to save protected FX9 source") from exc


def _f32(value):
    answer, = struct.unpack("<f", struct.pack("<f", value))
    _need(math.isfinite(answer), "nonfinite FX9 projection")
    return answer


def _word(value):
    return struct.pack(">f", value).hex()


def _float(word):
    return struct.unpack(">f", bytes.fromhex(word))[0]


def _cross(a, b, point):
    return (b[0] - a[0]) * (point[1] - a[1]) - (b[1] - a[1]) * (point[0] - a[0])


def _weights(points, point, area):
    a, b, c = points
    return tuple(_cross(x, y, point) / area for x, y in ((b, c), (c, a), (a, b)))


def _inspect(capture, ordinal, ordered):
    # Probe does not accept a replacement lens, chart, material or source.
    _need(type(ordinal) is int and ordinal == ORDINAL and type(ordered) is tuple
          and all(type(i) is int for i in ordered) and ordered == VERTICES,
          "FX9 wrong ordered triangle")
    actual = struct.unpack_from("<III", capture.chart_and_index, CHART_BYTES + 12 * ordinal)
    _need(actual == ordered, "FX9 occurrence is not the original ordered triangle")
    camera = json.loads(CAMERA)
    eye = camera["eye_q16"]
    rot = tuple(zip(*(tuple(map(_float, row)) for row in camera["view_matrix"]), strict=True))
    zoom_x, zoom_y, near, far, dz, bias = map(_float, camera["projection"])
    records, points, depths, old_y = [], [], [], []
    for index, expected in zip(actual, OWNERS, strict=True):
        _need(0 <= index < VB_ROWS, "FX9 vertex outside original buffer")
        vertex_offset = index * VB_STRIDE
        vb_words = struct.unpack_from(">8I", capture.vertex, vertex_offset)
        vb = struct.unpack_from("<8f", capture.vertex, vertex_offset)
        _need(all(math.isfinite(lane) for lane in vb), "nonfinite FX9 original vertex")
        dx, dy, dz_chart, owner = struct.unpack_from("<iiiI", capture.chart_and_index, 16 * index)
        position = struct.unpack_from("<iii", capture.q16, 12 * index)
        _need(owner == expected and position == tuple(o + v for o, v in
              zip(ORIGINS[owner], (dx, dy, dz_chart), strict=True)),
              "FX9 chart/canonical position mismatch")
        offsets = tuple(v - o for v, o in zip(position, eye, strict=True))
        _need(max(map(abs, offsets)) <= 2**24, "FX9 source coordinate loses exact binary32 ingress")
        p = tuple(v * j / 262144 for v, j in zip(offsets, camera["reflection"], strict=True))
        view = []
        for column in rot:
            a, b, c = (_f32(v * basis) for v, basis in zip(p, column, strict=True))
            view.append(_f32(_f32(a + b) + c))
        x, y, w = view
        clip = (_f32(x * zoom_x), _f32(y * zoom_y), _f32(_f32(w * dz) - bias), w)
        _need(near < w < far and abs(clip[0]) < w and abs(clip[1]) < w and 0 < clip[2] < w,
              "FX9 triangle leaves the positive homogeneous clip aperture")
        px = (1 + clip[0] / w) * 512
        py = (1 - clip[1] / w) * 512
        points.append((px, py))
        depths.append(clip[2] / w)
        reciprocal = _f32(y * _float("3f400c4b"))
        _need(_word(reciprocal) != _word(clip[1]), "FX9 fixed source Y failed to distinguish reciprocal")
        old_y.append((1 - reciprocal / w) * 512)
        records.append({"index": index, "chart_owner": owner, "q16": position,
                        "original_vb_row_hex": "".join(f"{word:08x}" for word in vb_words),
                        "clip_bits": [_word(v) for v in clip], "pixel_1024": [px, py],
                        "depth_over_w": depths[-1]})
    area = _cross(*points)
    _need(abs(area) > 1, "FX9 depth probe is degenerate")
    center = tuple(sum(axis) / 3 for axis in zip(*points, strict=True))
    weights = _weights(points, center, area)
    outside = _weights(points, (0.5, 0.5), area)
    _need(all(abs(v - 1 / 3) < 1e-12 for v in weights) and min(outside) < 0,
          "FX9 inside or outside sample is invalid")
    return {
        "classification": "isolated-source-triangle-inspection-not-raster-or-material",
        "scope": SCOPE, "triangle_ordinal": ordinal, "ordered_vertices": actual,
        "clock_absolute_half_open": [START, END], "local_ticks": DURATION,
        "camera_sha256": sha256(CAMERA).hexdigest(), "source_projection_y_bits": camera["projection"][1],
        "internal_extent": camera["internal"], "reference_fhd_rect": camera["reference_fhd"],
        "assets": {name: {"bytes": count, "sha256": digest} for name, count, digest in ASSETS},
        "index_lane": {"bytes": IB_COUNT * 4, "sha256": IB_SHA},
        "vertices": records, "oriented_area_twice_px": area,
        "barycenter_1024": center, "weights": weights,
        "screen_linear_depth": sum(k * v for k, v in zip(weights, depths, strict=True)),
        "old_reciprocal_y_bits": "3f400c4b", "old_reciprocal_screen_y": old_y,
        "outside_probe": [0.5, 0.5], "outside_inside_triangle": False,
    }


def inspect(capture):
    return _inspect(capture, ORDINAL, VERTICES)
