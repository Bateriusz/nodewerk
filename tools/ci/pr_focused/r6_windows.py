"""NW-401 hosted private Windows roles. No demo execution or production outputs."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT / "tools"), str(ROOT / "tools/ci")]
BUILD = ROOT / "build"
ORIGINAL = BUILD / "r6-original"
PERMIT = BUILD / "permit.json"
CAPTURE = BUILD / "r6-capture"
POSITIVES = {"arm9.nwp", "arm11.nwp", "observer.bin"}
ARMS = (9, 11)
MAX_PACKET = 2 << 20
MAX_OBSERVER = 7 << 20
MAX_JSON = 128 << 10


def need(ok, message):
    if not ok:
        raise ValueError("R6: " + message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path, cap):
    need(path.is_file() and not path.is_symlink() and not path.is_junction()
         and path.stat().st_nlink == 1, "invalid private member " + path.name)
    with path.open("rb") as stream:
        raw = stream.read(cap + 1)
    need(0 < len(raw) <= cap, "member size " + path.name)
    return raw


def pairs(rows):
    need(len(dict(rows)) == len(rows), "duplicate JSON key")
    return dict(rows)


def decode(raw):
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda _: need(False, "invalid number"))


def encode(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def binding():
    b = decode(os.environ["NW_THETA_BINDING"])
    need(sys.platform == "win32" and os.environ.get("GITHUB_ACTIONS") == "true"
         and os.environ.get("GITHUB_RUN_ATTEMPT") == "1"
         and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
         and os.environ.get("GITHUB_REPOSITORY") == "Bateriusz/nodewerk"
         and type(b["attempt"]) is int and b["attempt"] == 1
         and str(b["run"]) == os.environ["GITHUB_RUN_ID"]
         and re.fullmatch("[0-9a-f]{40}", b["source"]), "not the admitted attempt")
    from bunt_raster_native import git
    need(git(ROOT, "rev-parse", "HEAD") == b["source"]
         and git(ROOT, "rev-parse", "HEAD^{tree}") == b["tree"], "wrong checkout")
    return b


def check_permit(b):
    need(isinstance(b.get("original"), dict) and b["original"].get("id")
         and b["original"].get("digest"), "missing original identity")
    raw = read(PERMIT, MAX_JSON)
    permit = decode(raw)
    need(set(permit) == {"binding","sha256","approved"} and permit["approved"] is True
         and encode(permit["binding"]) == encode(b)
         and set(permit["sha256"]) == POSITIVES, "foreign or incomplete permit")
    lawful = {}
    for name in sorted(POSITIVES):
        data = read(ORIGINAL / name, MAX_OBSERVER if name == "observer.bin" else MAX_PACKET)
        need(permit["sha256"][name] == sha(data), "unverified " + name)
        lawful[name] = data
    need(lawful["arm9.nwp"] != lawful["arm11.nwp"], "same lawful inputs")
    return raw, lawful


def private_project(path):
    """Reuse the Studio recipe privately. Replace only the generator and host."""
    from nw401_r6_overlay import generate_private
    from nw08_authoring_runtime_overlay import replace_once
    path.mkdir()
    generate_private(ROOT, path / "overlay")
    source = (ROOT / "src/studio/CMakeLists.txt").read_text(encoding="utf-8")
    start = source.index("set(_nw08_generated_runtime_dir")
    end = source.index("set(_nw08_player_sources", start)
    source = source[:start] + 'set(_nw08_generated_runtime_dir "' + '$' + '{CMAKE_CURRENT_SOURCE_DIR}/overlay")\n' + source[end:]
    source = replace_once(source, "nw_studio_preview_host.cpp", "nw401_r6_observer.cpp", "private R6 host")
    # This private observer crosses jobs alone; it must not need VS debug CRT DLLs.
    source += ('\nset_property(TARGET nw08_player_bootstrap nw08_package_player '
               'nodewerk-studio-preview PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreadedDebug")\n')
    (path / "CMakeLists.txt").write_text(source, encoding="utf-8")
    (path / "nw401_r6_observer.cpp").write_bytes((HERE / "nw401_r6_observer.cpp").read_bytes())


def compile_windows(scratch, dxc, b):
    import bunt_raster_native as native
    import nw401_r6 as r6
    import runner_budget
    slots = runner_budget.build_slots()
    tools = native.toolchain(ROOT, Path(os.environ["RUNNER_TEMP"]) / "nw01-bootstrap-provenance.json",
                             dxc, b["source"])
    runtime = scratch / "runtime"
    native.command(["cmake", "--preset", "clang-cl-dev", "-B", runtime],
                   cwd=ROOT, log=scratch / "configure.log")
    native.command(["cmake", "--build", runtime, "--target", "nw_offline_shaders",
                    "nw_offline_display_shader", "nw_graph_cli", "--parallel", str(slots)],
                   cwd=ROOT, log=scratch / "build.log")
    project = scratch / "private"
    private_project(project)

    def invoke(args, **kwargs):
        if args[:2] == ["cmake", "-S"]:
            need(args[2] == ROOT / "src/studio", "unexpected reader project")
            args[2] = project
        native.command(args, **kwargs)

    staging = scratch / "staging"
    staging.mkdir()
    observer = native.build_reader(ROOT, runtime, staging, tools, build_slots=slots, run=invoke)
    helper = runtime / "nw_graph_cli.exe"
    with r6.w.compiler._verified_nw02_executable(helper, runtime, expected_hash=native.digest(helper)):
        packets = r6.prepare_windows(scratch, dxc, tools["files"]["dxc.exe"]["sha256"], min(slots, 2))
    need(all(native.digest(entry["path"]) == entry["sha256"] for entry in tools["files"].values()),
         "tool changed")
    packets["observer.bin"] = read(observer, MAX_OBSERVER)
    from dependency_check import parse_pe64_sections_and_imports
    pe = parse_pe64_sections_and_imports(packets["observer.bin"])
    dlls = [dll.casefold() for dll in (*pe["imports"], *pe["delay_imports"])]
    need(pe["machine"] == 0x8664 and dlls and not any(
        name.startswith(("vcruntime", "msvcp", "concrt", "ucrtbased", "vccorlib"))
        for name in dlls), "observer depends on a non-inbox CRT")
    need(set(packets) == POSITIVES | {"wrong9.nwp", "wrong11.nwp"}, "producer roster")
    staged = scratch / "original"
    staged.mkdir()
    for name, raw in packets.items():
        (staged / name).write_bytes(raw)


def owned(label, argv, cwd, seconds, cleanup, *, build=False):
    import bounded_build
    start = time.monotonic()
    family = bounded_build.BuildFamily()
    window = bounded_build.Window(start + seconds, start + seconds + cleanup,
                                  start + seconds + cleanup, cleanup)
    trace = bounded_build.CommandObservation()
    stdout, stderr = bytearray(), bytearray()

    def sink(dest):
        def emit(raw):
            need(len(dest) + len(raw) <= MAX_JSON, "excessive command output")
            dest.extend(raw)
        return emit

    if build:
        env = {k:v for k,v in os.environ.items()
               if not any(x in k.upper() for x in ("TOKEN", "SECRET", "PASSWORD", "CREDENTIAL"))}
    else:
        env = {k:os.environ[k] for k in ("SYSTEMROOT","WINDIR","TEMP","TMP","COMSPEC")}
        env["PATH"] = str(Path(env["SYSTEMROOT"]) / "System32")
    result = bounded_build.run_command(label, argv, cwd=cwd, env=env, family=family,
                                       window=window, emit=sink(stdout), emit_stderr=sink(stderr),
                                       observation=trace)
    if result.status != "succeeded" or result.returncode != 0 or not result.safe_to_release:
        if build:
            print(stderr.decode("utf-8", "replace")[-2000:], file=sys.stderr)
        else:
            marker = re.search(rb"NW401_TYPED_INIT_FAILURE=[a-z-]+:[a-z0-9_-]+", stderr)
            if marker:
                print(marker.group().decode(), file=sys.stderr)
        raise ValueError(f"{label} failed, exit={result.returncode} cause={result.primary}")
    elapsed = time.monotonic() - start
    need(trace.exit_at is not None and trace.retired_at is not None and
         trace.exit_at - start <= seconds and 0 <= trace.retired_at - trace.exit_at <= cleanup
         and elapsed <= seconds + cleanup, "late or missing retirement")
    return bytes(stdout), math.ceil(elapsed * 1000)


def allocation(value, size):
    names = {"resources","upload","descriptor_bytes","swapchain","readback","projected"}
    need(set(value) == names and all(type(n) is int and n >= 0 for n in value.values())
         and value["resources"] > 0 and value["descriptor_bytes"] % 64 == 0
         and value["swapchain"] == 0 and value["readback"] >= size
         and value["projected"] == sum(value[k] for k in names - {"projected"})
         and value["projected"] <= 128 << 20, "readback-inclusive memory")


def init_windows(scratch, b):
    from debris_retained_geometry import adapter_identity
    permit, lawful = check_permit(b)
    staging = scratch / "result"
    staging.mkdir()
    records, hashes, first = [], {}, None
    for arm in ARMS:
        cwd = scratch / f"arm{arm}"
        capture = cwd / "capture"
        capture.mkdir(parents=True)
        packet = f"arm{arm}.nwp"
        (cwd / packet).write_bytes(lawful[packet])
        (cwd / "permit.json").write_bytes(permit)
        exe = cwd / "observer.exe"
        exe.write_bytes(lawful["observer.bin"])
        need(check_permit(b) == (permit,lawful) and read(exe, MAX_OBSERVER) == lawful["observer.bin"],
             "permit or observer changed before entry")
        out, elapsed = owned(f"R6 INIT {arm}", [exe, str(arm), sha(lawful[packet]), sha(permit)],
                             cwd, 50, 10)
        ready, event = [decode(line) for line in out.splitlines()]
        adapter = adapter_identity(ready, sha(lawful[packet]), "ready")
        if first is None:
            first = adapter
        need(adapter == first, "WARP adapter changed between arms")
        metadata = event.copy()
        allocation(metadata.pop("vertices_copy"), 1920)
        allocation(metadata.pop("indices_copy"), 240)
        need(encode(metadata) == encode(dict(event="typed-retained-init", vertices=1920, indices=240,
             frames_rendered=0, frames_presented=0, fence_retired=True)), "native INIT lifecycle")
        need({p.name for p in capture.iterdir()} == {"vertices.bin", "indices.bin"}, "capture roster")
        for part, size in (("vertices", 1920), ("indices", 240)):
            name = f"arm{arm}-{part}.bin"
            raw = read(capture / f"{part}.bin", size)
            need(len(raw) == size, "short capture")
            (staging / name).write_bytes(raw)
            hashes[name] = sha(raw)
        records.append(dict(flags=arm, ready=ready, event=event, retired=True, elapsed_ms=elapsed))
    (staging / "observations.json").write_bytes(encode(dict(binding=b, sha256=hashes, arms=records)))
    staging.rename(CAPTURE)


def main(argv):
    b = binding()
    if argv[:1] == ["_compile"] and len(argv) == 3:
        compile_windows(Path(argv[1]), Path(argv[2]), b)
        return
    BUILD.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="r6-", dir=BUILD) as tmp:
        scratch = Path(tmp)
        if argv == ["init"]:
            need(not CAPTURE.exists(), "stale capture")
            init_windows(scratch, b)
        else:
            need(len(argv) == 2 and argv[0] == "prepare" and not ORIGINAL.exists(), "invalid build role")
            owned("R6 Windows compile", [sys.executable, "-I", "-B", Path(__file__).resolve(),
                  "_compile", scratch, Path(argv[1]).resolve(strict=True)], ROOT, 580, 20, build=True)
            (scratch / "original").rename(ORIGINAL)


if __name__ == "__main__":
    main(sys.argv[1:])
