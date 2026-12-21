"""One neutral R6 Linux replay, then an independent, capture-only join.

The workflow authenticates the source, artifact identities and outer lease.
Only the parent writes the permit, after successful service retirement.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
BUILD = ROOT / "build"
DXC = "r6-dxc.tar.gz"
REPLAY = "r6-replay.json"
PERMIT = "permit.json"
CAPTURE = "r6-capture"
ORIGINAL = "r6-original"
ARMS = (9, 11)
ALLOWED = ("arm9.nwp", "arm11.nwp", "observer.bin")
SIZES = {f"arm{arm}-{part}.bin": size for arm in ARMS
         for part, size in (("vertices", 1920), ("indices", 240))}
LIMIT = 128 << 10
sys.path[:0] = [str(ROOT / sub) for sub in ("tools", "tools/ci", "tools/ci/pr_focused")]


def need(value, message):
    if not value:
        raise ValueError("R6 Linux: " + message)


def encode(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def parse(raw):
    def pairs(items):
        result = dict(items)
        need(len(result) == len(items), "duplicate key")
        return result

    need(0 < len(raw) <= LIMIT, "record length")
    value = json.loads(raw, object_pairs_hook=pairs)
    need(type(value) is dict and len(encode(value)) <= LIMIT, "record shape")
    return value


def read(path, limit=LIMIT):
    need(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1
         and 0 < path.stat().st_size <= limit, "input member")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    need(len(raw) == path.stat().st_size <= limit, "changed input")
    return raw


def digest(raw):
    return sha256(raw).hexdigest()


def write(name, raw):
    with (BUILD / name).open("xb") as stream:
        stream.write(raw)


def prepare():
    from solid_surface_shader_verify import _official_archive_bytes

    BUILD.mkdir(exist_ok=True)
    path = BUILD / DXC
    if not path.exists():
        write(DXC, _official_archive_bytes())
    _official_archive_bytes(path)


def replay(binding, end):
    import nw401_r6 as r6
    import raster_shader_verify as raster
    import solid_surface_shader_verify as solid

    class Bounded(solid.SolidSurfaceReplay):
        launches = 0

        def _run(self, args):
            need(self.launches < 59 and time.monotonic() < end, "replay resource bound")
            self.launches += 1
            return super()._run(args)

    folder = BUILD / ORIGINAL
    need({p.name for p in folder.iterdir()} == {*r6.ROSTER, "observer.bin"}, "original roster")
    packets = {name: read(folder / name, r6.w.MAX_PACKAGE) for name in r6.ROSTER}
    hashes = {k: digest(v) for k, v in packets.items()}
    hashes["observer.bin"] = digest(read(folder / "observer.bin", 7 << 20))
    archive = BUILD / DXC
    solid._official_archive_bytes(archive)
    with solid.shared_replay_archive(archive, owned_group=True):
        with Bounded(archive=archive, expires=end) as tools:
            evidence = r6.replay_linux(packets, raster.RasterShaderReplay(tools))
            metrics = tools.metrics()
            # Eight shared writers, two independently compiled wrong peers,
            # two deliberate mismatches. Every actual blob is validated + dumped.
            need(metrics["matched_slots"] == 10 and 1 <= metrics["distinct_compiles"] <= 10
                 and tools.launches == 3 + 3 * metrics["distinct_compiles"] + 2 * 12,
                 "unexpected replay coverage")
            metrics["direct_tool_launches"] = tools.launches
    return dict(binding=binding, sha256=hashes, source=r6.SOURCE_SHA, metrics=metrics, **evidence)


def validate_replay(record, binding):
    import nw401_r6 as r6

    need(set(record) == {"binding", "sha256", "source", "metrics", "writers", "negatives", "replays"}
         and encode(record["binding"]) == encode(binding) and record["source"] == r6.SOURCE_SHA
         and set(record["sha256"]) == {*r6.ROSTER, "observer.bin"}, "unbound replay")
    def valid(h):
        return type(h) is str and re.fullmatch("[0-9a-f]{64}", h)
    hashes = record["sha256"]
    need(all(valid(h) for h in hashes.values()) and len(set(hashes.values())) == 5, "artifact hashes")
    metrics = record["metrics"]
    count = metrics["distinct_compiles"]
    need(type(count) is int and 1 <= count <= 10 and metrics["matched_slots"] == 10
         and metrics["direct_tool_launches"] == 27 + 3 * count <= 59, "tool accounting")
    roles = record["replays"]
    need(set(roles) == {"9", "11"} and roles["9"] == roles["11"]
         and set(roles["9"]) == {str(slot) for slot in r6.w.GEOMETRY_WRITERS}, "actual slots")
    expected = []
    for slot in sorted(r6.w.GEOMETRY_WRITERS):
        row = roles["9"][str(slot)]
        need(set(row) == {"windows_dxil_sha256", "linux_dxil_sha256", "canonical_ir_sha256"}
             and all(valid(h) for h in row.values()), "program receipt")
        expected.append([slot, row["windows_dxil_sha256"]])
    need(encode(record["writers"]) == encode([[arm, expected] for arm in ARMS]), "writer mismatch")
    wrong = {roles["9"][str(r6.PEER)]["windows_dxil_sha256"]}
    for arm, negative in zip(ARMS, record["negatives"], strict=True):
        need(len(negative) == 5 and encode(negative[:4]) == encode([arm, 604, "actual-program-mismatch", 0])
             and valid(negative[4]) and negative[4] not in wrong, "wrong-peer evidence")
        wrong.add(negative[4])
    return dict(binding=binding, sha256={k: hashes[k] for k in ALLOWED}, approved=True)


def observed(row, arm, packet):
    need(set(row) == {"flags", "ready", "event", "retired", "elapsed_ms"}
         and type(row["flags"]) is int and row["flags"] == arm and row["retired"] is True
         and type(row["elapsed_ms"]) is int and 0 < row["elapsed_ms"] <= 60000, "retirement")
    ready = dict(row["ready"])
    need(ready.pop("package_sha256") == packet and ready["event"] == "ready"
         and ready["adapter_identity_queried"] is True and ready["adapter_is_software"] is True
         and ready["adapter_vendor_id"] == 0x1414 and ready["adapter_device_id"] == 0x8c
         and all(type(ready[k]) is int for k in ("adapter_vendor_id", "adapter_device_id",
                 "adapter_subsystem_id", "adapter_luid_low", "adapter_luid_high", "windows_build_number"))
         and type(ready["driver_version"]) is str and ready["driver_version"], "WARP identity")
    event = dict(row["event"])
    for part, size in (("vertices", 1920), ("indices", 240)):
        allocation = dict(event.pop(part + "_copy"))
        projected = allocation.pop("projected")
        need(set(allocation) == {"resources", "upload", "descriptor_bytes", "swapchain", "readback"}
             and all(type(v) is int and v >= 0 for v in allocation.values())
             and allocation["resources"] > 0 and allocation["descriptor_bytes"] % 64 == 0
             and allocation["swapchain"] == 0 and allocation["readback"] >= size
             and type(projected) is int and projected == sum(allocation.values()) <= 128 << 20,
             "allocation")
    need(encode(event) == encode(dict(event="typed-retained-init", vertices=1920, indices=240,
         frames_rendered=0, frames_presented=0, fence_retired=True)), "INIT-only event")
    return ready


def join(binding):
    import neutral_rgt1_init as witness

    original = read(BUILD / REPLAY)
    permit = read(BUILD / PERMIT)
    checked = validate_replay(parse(original), binding)
    need(encode(checked) == encode(parse(permit)), "permit mismatch")
    folder = BUILD / CAPTURE
    need({p.name for p in folder.iterdir()} == {*SIZES, "observations.json"}, "capture roster")
    raw = read(folder / "observations.json")
    observations = parse(raw)
    need(set(observations) == {"binding", "arms", "sha256"}
         and encode(observations["binding"]) == encode(binding), "capture binding")
    adapters = [observed(row, arm, checked["sha256"][f"arm{arm}.nwp"])
                for arm, row in zip(ARMS, observations["arms"], strict=True)]
    need(encode(adapters[0]) == encode(adapters[1]), "changed adapter")
    buffers = {name: read(folder / name, size) for name, size in SIZES.items()}
    hashes = {k: digest(v) for k, v in buffers.items()}
    need(hashes == observations["sha256"], "changed capture")
    witness.compare_captures(*buffers.values())
    return dict(binding=binding, replay_sha256=digest(original), permit_sha256=digest(permit),
                observations_sha256=digest(raw), sha256=hashes, neutral_init=True, physical=False)


def isolated(mode, binding):
    # The transient service has a private network, cgroup and scratch space.
    # Only public, immutable inputs are mounted across the hidden runner home.
    seconds = 35 if mode == "replay" else 8
    deadline = time.monotonic() + seconds
    inputs = [ORIGINAL, DXC] if mode == "replay" else [REPLAY, PERMIT, CAPTURE]
    mounts = ["tools", "tests/pr_focused"] + ["build/" + name for name in inputs]
    props = ["PrivateNetwork=yes", "PrivateTmp=yes", "PrivateDevices=yes", "DynamicUser=yes",
             "NoNewPrivileges=yes", "ProtectSystem=strict", "ProtectHome=tmpfs",
             "ProtectProc=invisible", "CapabilityBoundingSet=", "RestrictAddressFamilies=none",
             "MemoryMax=1G", "MemorySwapMax=0", "TasksMax=32", "KillMode=control-group", "ExitType=cgroup",
             "OOMPolicy=kill", "RuntimeMaxSec=" + str(seconds), "TimeoutStopSec=2",
             "TemporaryFileSystem=/opt:ro"]
    for name in mounts:
        path = ROOT / name
        need(path.resolve() == path and path.exists() and re.fullmatch(r"/[A-Za-z0-9_./-]+", str(path)),
             "mount identity")
        props.append(f"BindReadOnlyPaths={path}:/opt/r6/{name}")
    cmd = ["/usr/bin/sudo", "-n", "/usr/bin/systemd-run", "--quiet", "--wait", "--collect",
           "--pipe", "--service-type=exec", *["--property=" + p for p in props],
           "/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "LC_ALL=C", "TMPDIR=/tmp",
           "/usr/bin/python3", "-I", "-B", "-S", "/opt/r6/tools/ci/pr_focused/r6_linux.py", "_" + mode]
    with tempfile.TemporaryFile() as output:
        subprocess.run(cmd, input=encode(binding), stdout=output, stderr=subprocess.DEVNULL,
                       env={"PATH": "/usr/bin:/bin"}, check=True, timeout=seconds + 4)
        need(time.monotonic() < deadline, "late receiver")
        output.seek(0)
        return parse(output.read(LIMIT + 1))


def main(mode):
    need(sys.platform == "linux", "Linux required")
    if mode == "prepare":
        prepare()
        return
    if mode in ("_join", "_replay"):
        # Stock replay requires a private process group for its pinned tool children.
        if os.getpgrp() != os.getpid():
            os.setpgid(0, 0)
        binding = parse(sys.stdin.buffer.read(LIMIT + 1))
        value = replay(binding, time.monotonic() + 35) if mode == "_replay" else join(binding)
        sys.stdout.buffer.write(encode(value))
        return
    binding = parse(os.environ["NW_THETA_BINDING"].encode())
    need(type(binding["attempt"]) is int and binding["attempt"] == 1
         and binding["original"]["id"] and binding["original"]["digest"], "missing authority")
    if mode == "replay":
        prepare()
        record = isolated(mode, binding)
        permit = validate_replay(record, binding)
        write(REPLAY, encode(record))
        write(PERMIT, encode(permit))
    else:
        need(mode == "join", "unsupported mode")
        result = isolated(mode, binding)
        need(encode(result["binding"]) == encode(binding) and result["neutral_init"] is True
             and result["physical"] is False, "invalid join")
        write("r6-result.json", encode(result))


if __name__ == "__main__":
    main(*sys.argv[1:])
